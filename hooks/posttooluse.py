#!/usr/bin/env python3
"""PostToolUse hook for drogon plugin.
Detects common drogon API violations in C++/CSP/config files after edits.
Outputs warnings via systemMessage; never blocks (PostToolUse is post-hoc).

Also usable as a standalone scanner for hosts without hooks (Gemini/Qoder/
Trae/...) and for CI:

    python posttooluse.py --scan [--format human|json] [--strict] PATH...

Each PATH is a file or directory (walked recursively); only files whose
category matches a violation list are reported. All paths must stay under
the current working directory. --strict exits 1 when violations are found.

Rule model (v0.4.0+): every rule carries a stable ``rule_id`` plus ``severity``,
``guide`` (the skill that documents the fix), optional ``flags``, and optional
``gate``. ``--scan`` JSON output is a **backward-compatible superset**: the
original ``findings[].violations`` (list of messages) and ``total`` are
unchanged, each finding carries ``rules`` with ``line`` (1-based), and top-level
visibility counters ``suppressed``, ``excluded_files``, and ``rule_exclusions``
record all declarative exemptions.
"""
import fnmatch
import json
import os
import re
import sys
from typing import Dict, List, NamedTuple, Optional, Set, Tuple

# ---------------------------------------------------------------------------
# Rule database.
#
# Every rule is a Rule(rule_id, severity, pattern, message, guide, flags, gate):
#   rule_id   stable identifier ("CPP.001") — referenced by tests, the
#             consistency gate and the human/JSON output
#   severity  "error" | "warning"
#   guide     the skill that documents the fix (loaded on demand by the model)
#   flags     defaults to 0 (case-sensitive). Only genuinely case-insensitive
#             patterns (CSP tags) opt into re.IGNORECASE.
#   gate      defaults to "". "!name" skips the rule when gate regex ``name``
#             matches the file's full context (falsifiable premise exclusion).
#
# C++ identifiers (done(), ASSERT_*, createDbClient, ...) MUST stay
# case-sensitive, otherwise isDone() / task.done are false positives
# (the v0.1.0 regression this suite guards).
# ---------------------------------------------------------------------------


class Rule(NamedTuple):
    rule_id: str
    severity: str
    pattern: str
    message: str
    guide: str
    flags: int = 0
    gate: str = ""


# Falsifiable premise gates (Phase 1: only gtest-include for TEST.002).
# Must be anchored to line start so comments/strings never trigger a false negative.
GATES: Dict[str, "re.Pattern"] = {
    "gtest-include": re.compile(r'(?m)^\s*#\s*include\s*[<"][^<>"]*(?:gtest|gmock)/'),
}


# C++ source files (.h, .cc, .cpp, .cxx, .hpp)
CPP_RULES: List[Rule] = [
    # --- Nonexistent macros ------------------------------------------------
    Rule("CPP.001", "error", r"\bFILTER_ADD\b",
         "FILTER_ADD macro does not exist. Use app().registerFilter(std::make_shared<YourFilter>()) instead.",
         "drogon-gen-filter"),
    Rule("CPP.002", "error", r"\bADD_MIDDLEWARE\b",
         "ADD_MIDDLEWARE macro does not exist. Use app().registerMiddleware(std::make_shared<YourMiddleware>()) instead.",
         "drogon-gen-middleware"),
    Rule("CPP.003", "error", r"\bMETHOD_LIST_ADD\b",
         "METHOD_LIST_ADD does not exist. WebSocket controllers use WS_PATH_ADD(path, ...) "
         "or WS_CORO_PATH_ADD(path, ...) (drogon >= v1.9.14).",
         "drogon-gen-websocket"),
    # --- Deprecated APIs ---------------------------------------------------
    Rule("CPP.004", "error", r"\bcreateDbClient\b",
         "createDbClient() is deprecated. Use addDbClient() instead (HttpAppFramework.h).",
         "drogon-gen-db-config"),
    # --- Coroutines --------------------------------------------------------
    # AsyncTask that co_awaits without try/catch risks std::terminate on an
    # uncaught exception. Single-line signature matching is unreliable for
    # coroutines, so this stays advisory. Task<HttpResponsePtr> is
    # intentionally NOT flagged (the framework handles response+exceptions).
    Rule("CPP.005", "warning", r"\bAsyncTask\b(?:(?!\btry\b).){0,200}?\bco_await\b",
         "AsyncTask with co_await: wrap the body in try/catch — an uncaught exception calls "
         "std::terminate. Prefer Task<HttpResponsePtr> (the framework handles response+exceptions).",
         "drogon-gen-coroutine-handler", re.DOTALL),
    Rule("CPP.006", "error",
         r"class\s+\w+\s*:\s*public\s+HttpMiddleware\s*<\s*\w+\s*,\s*false\s*>[^}]*\bco_await\b",
         "co_await inside a callback-style HttpMiddleware. Coroutine middleware must derive from "
         "HttpCoroMiddleware<T, false>, not HttpMiddleware<T, false> (HttpMiddleware.h:111).",
         "drogon-gen-coroutine-handler"),
    # --- HttpClient sync deadlock -----------------------------------------
    # Matches the sync overload client->sendRequest(req) / sendRequest(req, timeout)
    # (no callback parameter) — it has a deadlock assert when called from the loop thread.
    # 回归(L6):timeout 实参常是具名变量(kTimeout/req_timeout),不止数字字面量;
    # 只放行"名字含 timeout"的标识符,避免把 sendRequest(req, cb) 的回调变量误报。
    Rule("CPP.007", "error",
         r"->\s*sendRequest\s*\(\s*[^,()]+(?:,\s*(?:[\d.]+|0[xX][\da-fA-F]+"
         r"|\w*(?:[Tt]imeout|TIMEOUT)\w*)\s*)?\)",
         "HttpClient synchronous sendRequest(req [, timeout]) has a deadlock assert and must NOT be "
         "called in the event-loop thread / handler. Use the async overload sendRequest(req, callback) "
         "or sendRequestCoro() (HttpClient.h:130). Calling from your own non-event-loop thread "
         "(test clients, standalone smoke mains) is legitimate — if so, append "
         "`// drogon-scan-ignore: CPP.007` to the call line.",
         "drogon-gen-http-client"),
    # --- Session naked subscript ------------------------------------------
    # 回归(基线内事实错误 B3, v1.9.13):Session 类根本没有 operator[]
    # (Session.h 只有 get<T>/getOptional<T>/modify<T>/insert/erase/find),
    # 旧消息把它描述成"返回 std::any& 可用但易错",前提就是错的。
    Rule("CPP.008", "warning", r"session\w*(?:\s*\(\s*\))?\s*->\s*operator\s*\[\s*\]",
         "Session has no operator[] — this form does not compile (Session.h). "
         "Use getOptional<T>() / get<T>() to read and modify<T>() to write.",
         "drogon-gen-session-auth"),
    # --- Advice registered inside a handler --------------------------------
    # Scoped to a registration that appears inside a function taking an
    # HttpRequestPtr/HttpResponsePtr — i.e. a handler body. Registering advice
    # in main() (before app().run()) is correct and must NOT be flagged.
    Rule("CPP.009", "error",
         r"(?:HttpRequestPtr|HttpResponsePtr)\b[^{}]{0,160}\{[^{}]{0,240}?"
         r"\bregister(SyncAdvice|PreRoutingAdvice|PostRoutingAdvice|PreHandlingAdvice|"
         r"PostHandlingAdvice|PreSendingAdvice|BeginningAdvice|NewConnectionAdvice|"
         r"HttpResponseCreationAdvice|SessionStartAdvice|SessionDestroyAdvice)\s*\(",
         "Advice must be registered before app().run(), never dynamically inside a handler "
         "(HttpAppFramework.h:273-441, 920-928).",
         "drogon-gen-advice"),
    # --- jsoncpp brace-list "object" ---------------------------------------
    # 回归(基线内事实错误 B45, v1.9.13):jsoncpp 的 Json::Value 没有 initializer_list
    # 构造(value.h 在 1.9.5/1.9.6/1.9.7/master 均 0 命中),`Json::Value({{"k","v"}})`
    # 会匹配 Value(const String&) 并用两个无关字面量的首尾指针构造 std::string——
    # 编译通过、非 JSON 对象、且是未定义行为,所以必须由钩子兜底而不是靠编译器。
    # 模式取 `[({]\s*\{` 而非 `\(\s*\{\{`:评审实测出换写法就绕过(`Json::Value({ { … })`、
    # `Json::Value{{ … }}`)。仍漏 `Json::Value body{{…}}`(变量名插在中间,加宽要引入
    # `\w+` 回溯,ReDoS 代价不值),覆盖形态由 tests/test_posttooluse.py 的拼写表钉住。
    Rule("CPP.010", "error", r"\bJson::Value\s*[({]\s*\{",
         "Json::Value has no initializer_list constructor — this compiles but is undefined "
         "behavior (it matches Value(const String &)) and yields no JSON object. "
         'Build it explicitly: Json::Value body; body["k"] = "v";',
         "drogon-gen-lambda-handler"),
    # --- Coroutine inside callback-style WebSocketController (v1.9.14+) ----
    # Advisory (warning): manual drogon::async_run([]() -> Task<> { co_await ...; })
    # inside a callback WebSocketController is valid C++20, so never hard-block.
    # Bounded quantifiers prevent ReDoS on pathological repeated class headers;
    # known advisory trade-off: `[^}]{0,600}?` does not reach `co_await` beyond
    # 600 chars from class `{` or after a preceding method's closing `}`.
    Rule("CPP.011", "warning",
         r"\bclass\s+[A-Za-z_]\w*(?:\s+final)?\s*:[^{;]{0,200}\b(?:drogon::)?WebSocketController\s*<[^<>;]{1,120}>[^{;]{0,60}\{[^}]{0,600}?\bco_await\b",
         "co_await inside a callback-style WebSocketController. In drogon >= 1.9.14, prefer "
         "deriving from WebSocketCoroController<T> and overriding handleNewMessageCoro / "
         "handleNewConnectionCoro / handleConnectionClosedCoro (WebSocketController.h:171). "
         "If you are intentionally bridging via drogon::async_run, append "
         "`// drogon-scan-ignore: CPP.011`.",
         "drogon-gen-websocket"),
]

# CSP template files (.csp) — tags are case-insensitive in practice, so these
# rules opt into re.IGNORECASE (matching the comment intent that v0.3.x only
# documented but never implemented).
CSP_RULES: List[Rule] = [
    # 回归(L6):`{{` 与 `}}` 分行书写的 Jinja 风格输出同样非法——内容类跨行匹配。
    # 回归(第四轮 F1/ReDoS):内容类排除 `{`,锚点回溯被下一个 `{{` 截断为 O(锚距);
    # 旧 `[^}]|\}(?!\})` 形态放行 `{`,连排 `{{` 病态输入实测 61.5s。
    Rule("CSP.001", "error", r"\{\{[^{]*\}\}",
         "{{ }} is Jinja2/Mustache syntax, not supported by drogon CSP. Use [[ key ]] for inline output.",
         "drogon-gen-csp-view", re.IGNORECASE),
    Rule("CSP.002", "error", r"<%raw%>|<\/%raw%>",
         "<%raw%>...</%raw%> does not exist in drogon CSP.",
         "drogon-gen-csp-view", re.IGNORECASE),
    Rule("CSP.003", "error", r"<%viewpath\s",
         "<%viewpath> does not exist. Use <%view name %> to include a sub-view.",
         "drogon-gen-csp-view", re.IGNORECASE),
    Rule("CSP.004", "warning", r"@@\w+@@",
         "@@key@@ wrapping syntax does not exist. @@ is a standalone reference to HttpViewData, "
         "used only inside <%c++ %> blocks.",
         "drogon-gen-csp-view", re.IGNORECASE),
    Rule("CSP.005", "error", r"<%extends\s",
         "<%extends> does not exist. Use <%layout name %> at the top of the .csp file.",
         "drogon-gen-csp-view", re.IGNORECASE),
    Rule("CSP.006", "error", r"\{%\s*if\b|\{%\s*for\b|\{%\s*end\b",
         "{% if %}/{% for %}/{% end %} block tags are not supported by drogon CSP. "
         "Use <%c++ %> blocks for control flow. (Single-value {% key %} is valid for interpolation.)",
         "drogon-gen-csp-view", re.IGNORECASE),
]

# Config files (config.json, config.yaml, config.yml) — JSON/YAML keys are case-sensitive
# 回归(R6):此前模式只接受带双引号的 JSON 键,YAML 形态(`password: secret`)整体
# 漏报。分支二用 `(?<![\w."])` 挡住 db_password 这类前后缀粘连,避免新误报。
# 回归(基线内事实错误 B1/B2, v1.9.13 实证):
#   - B2: `password` 是 `passwd` 为空时的**合法回退键**(ConfigLoader.cc:553-557
#     与 634-639),不是错误 → severity 降为 warning,措辞改"首选 passwd"。
#   - B1: `username` 只在 db_clients 段是错的(ConfigLoader.cc:552 用 `user`);
#     redis_clients 段的 `username` 是 **Redis 6.0 ACL 的正确键名**(:634),
#     一刀切判 error 会诱导用户把对的配置改坏(ACL 用户名被静默丢弃)。
#     → 按段判定:JSON 分支用 `[^\]]` 天然挡住数组边界;YAML 分支逐行只吃
#     缩进行,遇到顶格段头(redis_clients:)即终止。两个分支都有步数上界,
#     重复锚点不会退化成 O(n²)(第四轮 F1 的教训)。
CONFIG_RULES: List[Rule] = [
    Rule("CFG.001", "warning", r'"password"\s*:|(?<![\w."])password\s*:',
         '"password" found — drogon prefers "passwd"; "password" is only read as a '
         'fallback when "passwd" is empty (ConfigLoader.cc:553-557, 634-639). '
         'Use "passwd" to avoid ambiguity.',
         "drogon-gen-db-config"),
    Rule("CFG.002", "error",
         r'"db_clients"\s*:\s*\[[^\]]{0,600}?"username"\s*:'
         r'|^db_clients[ \t]*:(?:\r?\n[ \t]+(?:-[ \t]+)?[^\r\n]*?)*?'
         r'\r?\n[ \t]+(?:-[ \t]+)?username[ \t]*:',
         '"username" inside db_clients — drogon reads the database user from "user" '
         '(ConfigLoader.cc:552). Change to "user". NOTE: "username" is the CORRECT key '
         'in redis_clients (Redis 6.0 ACL, ConfigLoader.cc:634) — do not rename it there.',
         "drogon-gen-db-config", re.MULTILINE),
    Rule("CFG.003", "error",
         r'"ssl"\s*:\s*"[^"]*"|(?<![\w."])ssl\s*:\s*["\'][^"\']*["\']',
         '"ssl" must be a boolean (true/false), not a string.',
         "drogon-setup-config"),
]

# Test files (*test*.cc, *test*.cpp, files in test/ or tests/)
# C++ identifiers — case-sensitive to avoid isDone() / task.done false positives.
TEST_RULES: List[Rule] = [
    Rule("TEST.001", "error", r"\bdone\s*\(\s*\)",
         "done() callback does not exist in DROGON_TEST. Use CHECK/REQUIRE/MANDATE assertions "
         "inside async callbacks, or queueInLoop() for event-loop scheduling.",
         "drogon-gen-test"),
    Rule("TEST.002", "error", r"\bASSERT_(EQ|NE|TRUE|FALSE|STREQ|STRNE|THROW|NO_THROW)\b",
         "ASSERT_* macros (gtest style) are not drogon test macros. "
         "Use CHECK(), REQUIRE(), MANDATE(), CHECK_THROWS(), etc. (drogon_test.h)",
         "drogon-gen-test", gate="!gtest-include"),
    Rule("TEST.003", "error", r"\bcreateDbClient\b",
         "createDbClient() is deprecated. Use addDbClient() before test::run() instead.",
         "drogon-gen-test"),
]

ALL_RULES: List[Rule] = CPP_RULES + CSP_RULES + CONFIG_RULES + TEST_RULES
KNOWN_RULE_IDS = frozenset(r.rule_id for r in ALL_RULES)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

EXT_CSP = {'.csp'}
EXT_CPP = {'.h', '.hh', '.hpp', '.hxx', '.cc', '.cpp', '.cxx', '.c', '.inc'}
EXT_CONFIG = {'.json', '.yaml', '.yml'}

# L0 static pruning (Phase 1): exact directory names + cmake-build-* prefix.
# Generic names (dist/out/target) are pruned ONLY at scan root depth 0 so
# source subdirectories like src/target/ or src/out/ are never silently skipped.
_PRUNE_DIRS_ANY_DEPTH = frozenset({
    "__pycache__", ".git", "node_modules", "build",
    "worktrees", "vendor", "third_party", "3rdparty", "venv",
})
_PRUNE_DIRS_ROOT_ONLY = frozenset({"dist", "out", "target"})
_PRUNE_PREFIXES = ("cmake-build-",)

_INLINE_IGNORE_RE = re.compile(
    r"drogon-scan-ignore(?P<next>-next-line)?\s*:\s*(?P<rest>.*)"
)
_RULE_ID_LIST_RE = re.compile(
    r"^(?P<ids>[A-Z]+\.\d+(?:\s*,\s*[A-Z]+\.\d+)*)(?=$|[^A-Za-z0-9_.])"
)

_HOOK_DISK_MAX_BYTES = 1024 * 1024  # 1 MiB cap for hook full-file gate reads


class ConfigError(ValueError):
    """Raised when .drogonscan.json is malformed or violates schema."""


class ScanConfig(NamedTuple):
    exclude: List[str]
    rule_excludes: Dict[str, List[str]]


_EMPTY_CONFIG = ScanConfig([], {})


def file_category(file_path: str) -> Optional[str]:
    """Return 'cpp', 'csp', 'config', 'test', or None based on file path."""
    base = os.path.basename(file_path)
    _, ext = os.path.splitext(file_path)
    ext_lower = ext.lower()

    # CSP first — distinct extension
    if ext_lower in EXT_CSP:
        return 'csp'

    # Config files
    if ext_lower in EXT_CONFIG or base in ('config.json', 'config.yaml', 'config.yml'):
        return 'config'

    # Test files — by exact path segment or exact filename pattern
    if ext_lower in EXT_CPP:
        return 'test' if _is_test_path(file_path, base) else 'cpp'

    return None


# 测试文件判定必须**精确**,禁止裸子串:
# `'test' in 'latest.cc'` 为真(la-te-st),会把普通源文件判成测试文件,
# 于是 `rules_for('test')` 叠加 TEST_RULES,让 `task.done()` 之类在正常代码里误报。
_TEST_DIR_SEGMENTS = frozenset({"test", "tests"})


def _is_test_path(file_path: str, base: str) -> bool:
    """路径段精确匹配(test/、tests/) 或 文件名前后缀精确匹配(test_*.cc、*_test.cc、*Test.cc)。"""
    segments = [s for s in file_path.replace("\\", "/").split("/") if s]
    # 目录段精确匹配(最后一段是文件名自身,已由下方文件名规则处理)
    if any(seg.lower() in _TEST_DIR_SEGMENTS for seg in segments[:-1]):
        return True
    stem, _ = os.path.splitext(base)
    stem_lower = stem.lower()
    return (
        stem_lower == "test"
        or stem_lower.startswith("test_")
        or stem_lower.endswith("_test")
        # CamelCase:大小写敏感的 "Test" 子串(刻意不用 lower,否则 latest/contest 又会中招)
        # 覆盖 UserTest.cc / MyTestSuite.cc / FooTestHelper.cc
        or "Test" in stem
    )


def _parse_inline_ignores(text: str) -> Tuple[Dict[int, Set[str]], Dict[int, Set[str]]]:
    """Parse line-level inline ignore markers (1-based line numbers).

    Returns ``(same_line_ignores, next_line_targets)`` where:
    - ``same_line_ignores[line_no]`` holds rule_ids ignored on ``line_no``.
    - ``next_line_targets[line_no]`` holds rule_ids ignored on ``line_no`` via
      a ``drogon-scan-ignore-next-line:`` marker on ``line_no - 1``.
    """
    same_line: Dict[int, Set[str]] = {}
    next_line_targets: Dict[int, Set[str]] = {}
    for line_no, line in enumerate(text.splitlines(), start=1):
        if "drogon-scan-ignore" not in line:
            continue
        for m in _INLINE_IGNORE_RE.finditer(line):
            rest = m.group("rest")
            id_m = _RULE_ID_LIST_RE.match(rest)
            if not id_m:
                continue
            ids = {tok.strip() for tok in id_m.group("ids").split(",")}
            if m.group("next"):
                next_line_targets.setdefault(line_no + 1, set()).update(ids)
            else:
                same_line.setdefault(line_no, set()).update(ids)
    return same_line, next_line_targets


def _gate_blocks_rule(rule: Rule, gate_text: str) -> bool:
    """Return True when ``rule.gate`` falsifies the rule's premise on ``gate_text``."""
    if not rule.gate:
        return False
    if rule.gate.startswith("!"):
        gate_re = GATES.get(rule.gate[1:])
        if gate_re is not None and gate_re.search(gate_text) is not None:
            return True
    return False


def scan_text_detailed(
    text: str,
    rules: List[Rule],
    gate_text: Optional[str] = None,
) -> Tuple[List[Tuple[Rule, int]], int]:
    """Scan ``text`` with gates and per-match inline ignore filtering.

    Returns ``(hits, suppressed_count)`` where ``hits`` is a deduplicated list
    of ``(Rule, first_unsuppressed_1_based_line)`` in rule order.
    """
    gate_src = text if gate_text is None else gate_text
    same_line, next_line_targets = _parse_inline_ignores(text)
    has_ignores = bool(same_line or next_line_targets)

    hits: List[Tuple[Rule, int]] = []
    seen: Set[str] = set()
    suppressed = 0

    for rule in rules:
        if _gate_blocks_rule(rule, gate_src):
            continue
        try:
            matches = re.finditer(rule.pattern, text, rule.flags)
            for m in matches:
                start_line = text.count("\n", 0, m.start()) + 1
                if has_ignores:
                    end_pos = max(m.start(), m.end() - 1)
                    end_line = text.count("\n", 0, end_pos) + 1
                    is_suppressed = (
                        any(
                            rule.rule_id in same_line.get(ln, ())
                            for ln in range(start_line, end_line + 1)
                        )
                        or rule.rule_id in next_line_targets.get(start_line, ())
                        or rule.rule_id in next_line_targets.get(end_line, ())
                    )
                    if is_suppressed:
                        suppressed += 1
                        continue
                if rule.rule_id not in seen:
                    seen.add(rule.rule_id)
                    hits.append((rule, start_line))
                if not has_ignores:
                    break
        except re.error:
            continue
    return hits, suppressed


def scan_text(text: str, rules: List[Rule]) -> List[Rule]:
    """Return the rules that match ``text`` (deduplicated by rule_id, in order)."""
    hits, _ = scan_text_detailed(text, rules)
    return [r for r, _ in hits]


def rules_for(category: str) -> List[Rule]:
    """Rule set for a file category; test files inherit the C++ rules too."""
    return {
        "cpp": CPP_RULES,
        "csp": CSP_RULES,
        "config": CONFIG_RULES,
        "test": TEST_RULES + CPP_RULES,
    }.get(category, [])


# Back-compat alias (v0.3.x callers/tests used ``violations_map_for``).
violations_map_for = rules_for


def extract_new_text(tool_input: dict) -> Optional[str]:
    """Extract the new/changed text from tool_input depending on tool type.

    回归(R5):畸形 payload(tool_input 非 dict 成员 / edits 是字符串数组)
    曾让本函数抛 AttributeError → traceback 逃逸,违反钩子的 never-blocks 契约。
    """
    # Write tool: 'content' field has the full new file content
    content = tool_input.get('content')
    if isinstance(content, str) and content:
        return content

    # Edit tool: 'new_string' field
    new_string = tool_input.get('new_string')
    if isinstance(new_string, str) and new_string:
        return new_string

    # MultiEdit tool: join edits with newline so inline ignore markers on one
    # edit cannot bleed into the next edit on the same line.
    edits = tool_input.get('edits')
    if isinstance(edits, list):
        parts = [e.get('new_string', '') for e in edits
                 if isinstance(e, dict) and isinstance(e.get('new_string'), str)]
        joined = '\n'.join(p for p in parts if p)
        if joined:
            return joined

    return None


# Codex 的 canonical 工具名是 apply_patch(codex-rs hook_names.rs;Write/Edit
# 只是 matcher 别名),payload 为 {"command": <patch 文本>} 且无 file_path。
# 回归(R3):按名白名单 + file_path 取值让扫描器在 Codex 上永远空转。
_PATCH_FILE_RE = re.compile(r"^\*\*\*\s+(?:Update|Add|Delete)\s+File:\s*(.+?)\s*$", re.M)


def apply_patch_sections(tool_input: dict) -> "List[tuple]":
    """Parse a Codex apply_patch payload into ``[(file_path, added_text), ...]``.

    Only '+' added lines are scanned — context/removed lines are pre-existing
    code the model did not write. Returns [] for anything that isn't a patch.
    """
    command = tool_input.get('command') if isinstance(tool_input, dict) else None
    if not isinstance(command, str) or "*** Begin Patch" not in command:
        return []
    sections: "List[tuple]" = []
    current: "Optional[list]" = None
    for line in command.splitlines():
        m = _PATCH_FILE_RE.match(line)
        if m:
            current = [m.group(1), []]
            sections.append(current)
            continue
        if line.startswith("***"):
            current = None
            continue
        if current is not None and line.startswith("+"):
            current[1].append(line[1:])
    return [(path, "\n".join(lines)) for path, lines in sections if lines]


# 黑名单而非白名单(R3):未知工具名(各宿主编辑工具命名不一:search_replace 等)
# 只要携带 file_path/content 或 apply_patch 补丁就应被扫描;明确非文件类工具秒退。
NON_FILE_TOOLS = frozenset({
    # Claude Code
    "Bash", "Read", "Grep", "Glob", "LS", "WebFetch", "WebSearch",
    "Agent", "Task", "TodoWrite", "NotebookRead", "KillShell", "Skill",
    "SlashCommand", "AskUserQuestion",
    # Codex / 小写别名(同为非文件编辑类)
    "read_file", "list_dir", "web_search", "search_files", "update_plan",
    "view_image", "run_command",
})


# ---------------------------------------------------------------------------
# Declarative config (.drogonscan.json) & glob matching
# ---------------------------------------------------------------------------


def _norm_relpath(rel: str) -> str:
    """Normalize a relative path to POSIX separators without leading './'."""
    p = rel.replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    return "" if p == "." else p


def _match_glob(rel_posix: str, pattern: str) -> bool:
    """Case-sensitive POSIX glob matching via fnmatchcase with /** & ancestor support."""
    pat = _norm_relpath(pattern)
    if not pat:
        return False
    if fnmatch.fnmatchcase(rel_posix, pat):
        return True

    parts = rel_posix.split("/")
    ancestors = ["/".join(parts[:i]) for i in range(1, len(parts))]

    if pat.endswith("/**"):
        prefix = pat[:-3]
        if prefix:
            if (
                fnmatch.fnmatchcase(rel_posix, prefix)
                or fnmatch.fnmatchcase(rel_posix, prefix + "/*")
                or any(fnmatch.fnmatchcase(anc, prefix) for anc in ancestors)
            ):
                return True

    return any(fnmatch.fnmatchcase(anc, pat) for anc in ancestors)


def _validate_pattern_list(value, field_name: str) -> List[str]:
    if not isinstance(value, list):
        raise ConfigError(f"invalid .drogonscan.json: '{field_name}' must be a list of strings")
    out: List[str] = []
    for idx, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            raise ConfigError(
                f"invalid .drogonscan.json: '{field_name}[{idx}]' must be a non-empty string"
            )
        out.append(item)
    return out


def load_scan_config(cwd: str) -> ScanConfig:
    """Load and strictly validate ``<cwd>/.drogonscan.json`` (raises ConfigError)."""
    cfg_path = os.path.join(cwd, ".drogonscan.json")
    if not os.path.lexists(cfg_path):
        return _EMPTY_CONFIG
    if _escapes_workspace(cfg_path, cwd):
        raise ConfigError("invalid .drogonscan.json: config file escapes working directory")
    try:
        with open(cfg_path, encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, ValueError) as exc:
        raise ConfigError(f"invalid .drogonscan.json: {exc}")

    if not isinstance(raw, dict):
        raise ConfigError("invalid .drogonscan.json: root must be a JSON object")

    allowed_top = {"exclude", "rules"}
    for key in raw:
        if key not in allowed_top:
            raise ConfigError(f"invalid .drogonscan.json: unknown top-level key {key!r}")

    exclude: List[str] = []
    if "exclude" in raw:
        exclude = _validate_pattern_list(raw["exclude"], "exclude")

    rule_excludes: Dict[str, List[str]] = {}
    if "rules" in raw:
        rules_obj = raw["rules"]
        if not isinstance(rules_obj, dict):
            raise ConfigError("invalid .drogonscan.json: 'rules' must be a JSON object")
        for rule_id, rcfg in rules_obj.items():
            if rule_id not in KNOWN_RULE_IDS:
                raise ConfigError(f"invalid .drogonscan.json: unknown rule_id {rule_id!r}")
            if not isinstance(rcfg, dict):
                raise ConfigError(
                    f"invalid .drogonscan.json: 'rules.{rule_id}' must be a JSON object"
                )
            for subkey in rcfg:
                if subkey != "exclude":
                    raise ConfigError(
                        f"invalid .drogonscan.json: unknown key {subkey!r} under 'rules.{rule_id}'"
                    )
            if "exclude" in rcfg:
                rule_excludes[rule_id] = _validate_pattern_list(
                    rcfg["exclude"], f"rules.{rule_id}.exclude"
                )

    return ScanConfig(exclude=exclude, rule_excludes=rule_excludes)


# ---------------------------------------------------------------------------
# Standalone scan mode (no-hook hosts + CI)
# ---------------------------------------------------------------------------


def _should_prune_dir(name: str, is_root_child: bool) -> bool:
    if name.startswith("."):
        return True
    if name in _PRUNE_DIRS_ANY_DEPTH:
        return True
    if any(name.startswith(p) for p in _PRUNE_PREFIXES):
        return True
    if is_root_child and name in _PRUNE_DIRS_ROOT_ONLY:
        return True
    return False


def _iter_scannable(root: str):
    """Yield files under root whose category has a violation list."""
    if os.path.isfile(root):
        if file_category(str(root)) is not None:
            yield root
        return
    for dirpath, dirnames, filenames in os.walk(root):
        is_root_child = (dirpath == root)
        dirnames[:] = [
            d for d in dirnames if not _should_prune_dir(d, is_root_child=is_root_child)
        ]
        for name in filenames:
            p = os.path.join(dirpath, name)
            if file_category(p) is not None:
                yield p


def _emit_scan_error(fmt: str, message: str) -> None:
    """错误输出也遵守 ``--format json`` 契约(新增 ``error`` 字段,纯增量)。

    回归来源:此前错误路径只写 stderr,调用方用 ``--format json`` 解析 stdout
    会拿到非 JSON,破坏 CI 集成。
    """
    if fmt == "json":
        print(json.dumps({"error": message, "findings": [], "total": 0},
                         ensure_ascii=False, indent=2))
    else:
        print(message, file=sys.stderr)


def _escapes_workspace(path: str, workspace_real: str) -> bool:
    """True when ``path``'s realpath lands outside ``workspace_real``(已 realpath)。

    回归(L4):顶层参数的 realpath 预检盖不住**目录内**指向外部的文件符号链接
    (os.walk 不跟随目录链接,但文件链接会被 open() 跟随)→ 逐文件复核用本函数。
    """
    rp = os.path.realpath(path)
    return not (rp == workspace_real or rp.startswith(workspace_real + os.sep))


def _record_pattern(matched_patterns: List[str], pattern: str) -> None:
    if pattern not in matched_patterns:
        matched_patterns.append(pattern)


def scan_paths(paths, fmt: str = "human", strict: bool = False) -> int:
    """Scan files/directories; print report; return process exit code."""
    cwd = os.path.realpath(os.getcwd())

    # Fail-closed config validation in scan mode
    try:
        config = load_scan_config(cwd)
    except ConfigError as exc:
        _emit_scan_error(fmt, str(exc))
        return 2

    resolved = []
    for p in paths:
        rp = os.path.realpath(p)
        # 边界护栏:被扫描路径必须在当前工作目录之内,防任意路径读取
        if not (rp == cwd or rp.startswith(cwd + os.sep)):
            _emit_scan_error(fmt, f"refused: {p} is outside the working directory")
            return 2
        resolved.append(rp)

    findings = []  # list of {file, violations: [msg], rules: [{rule_id, severity, guide, line}]}
    suppressed_total = 0
    excluded_files = 0
    rule_exclusions = 0
    matched_patterns: List[str] = []

    for rp in resolved:
        for f in _iter_scannable(rp):
            if _escapes_workspace(f, cwd):
                # L4:符号链接(或重解析点)把内容指到工作区外 → 不读其内容
                continue
            rel_os = os.path.relpath(f, cwd)
            rel_posix = _norm_relpath(rel_os)

            # Top-level config exclude skips the whole file without reading it
            matched_file_pat = next(
                (pat for pat in config.exclude if _match_glob(rel_posix, pat)), None
            )
            if matched_file_pat is not None:
                excluded_files += 1
                _record_pattern(matched_patterns, matched_file_pat)
                continue

            category = file_category(f)
            base_rules = rules_for(category)
            active_rules: List[Rule] = []
            for r in base_rules:
                pats = config.rule_excludes.get(r.rule_id)
                if pats:
                    matched_rule_pat = next(
                        (pat for pat in pats if _match_glob(rel_posix, pat)), None
                    )
                    if matched_rule_pat is not None:
                        rule_exclusions += 1
                        _record_pattern(matched_patterns, f"{r.rule_id}:{matched_rule_pat}")
                        continue
                active_rules.append(r)

            if not active_rules:
                continue

            try:
                text = open(f, encoding="utf-8", errors="ignore").read()
            except OSError:
                continue
            hits, suppressed = scan_text_detailed(text, active_rules)
            suppressed_total += suppressed
            if hits:
                findings.append({
                    "file": rel_os,
                    # 既有契约:violations 为人类可读消息列表(字段名与语义不变)
                    "violations": [r.message for r, _ in hits],
                    # 新增(纯增量):结构化规则元数据,含 1-based 行号
                    "rules": [
                        {
                            "rule_id": r.rule_id,
                            "severity": r.severity,
                            "guide": r.guide,
                            "line": line,
                        }
                        for r, line in hits
                    ],
                })

    if fmt == "json":
        print(json.dumps({
            "findings": findings,
            "total": sum(len(x["violations"]) for x in findings),
            "suppressed": suppressed_total,
            "excluded_files": excluded_files,
            "rule_exclusions": rule_exclusions,
        }, ensure_ascii=False, indent=2))
    else:
        if not findings:
            print("✅ no drogon API violations found")
        for item in findings:
            print(f"🔍 {item['file']}")
            for rule, msg in zip(item["rules"], item["violations"]):
                print(f"   - [{rule['rule_id']}] ({rule['severity']}) line {rule['line']}: {msg}")
        total = sum(len(x["violations"]) for x in findings)
        if total:
            print(f"\n{total} violation(s) across {len(findings)} file(s); fix and rerun, or block in CI with --strict")
        print(f"suppressed by inline markers: {suppressed_total}")
        pat_suffix = f" (patterns: {', '.join(matched_patterns)})" if matched_patterns else ""
        print(
            f"excluded by config: {excluded_files} file(s), "
            f"{rule_exclusions} rule-file skip(s){pat_suffix}"
        )
    return 1 if (strict and findings) else 0


def _utf8_stdio():
    # 回归(P1):钩子负载是 UTF-8 JSON,而 Windows 下重定向的 stdin 默认走
    # locale 编码(cp1252/cp936);strict 解码遇非法字节直接 UnicodeDecodeError
    # → traceback + rc=1。stdin 以 replace 读取:非法字节变 U+FFFD,扫描照常。
    # stdout/stderr 同因:违规消息含中文/破折号,strict 编码会抛 UnicodeEncodeError。
    for s in (sys.stdin, sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def _read_disk_text_for_gate(file_path: str, cwd: str) -> str:
    """Best-effort disk read (capped at 1 MiB) for hook gate evaluation."""
    target = file_path if os.path.isabs(file_path) else os.path.join(cwd, file_path)
    try:
        with open(target, "r", encoding="utf-8", errors="ignore") as fh:
            return fh.read(_HOOK_DISK_MAX_BYTES)
    except OSError:
        return ""


def scan_hook_snippet(
    file_path: str,
    new_text: str,
    cwd: Optional[str] = None,
) -> List[Rule]:
    """Shared hook evaluation entry point (PostToolUse & Antigravity PreToolUse).

    Applies fail-safe .drogonscan.json exclusions, full-disk gate evaluation,
    and per-match inline ignore filtering without ever raising on bad config/IO.
    """
    category = file_category(file_path)
    if category is None:
        return []

    work_dir = os.path.realpath(cwd or os.getcwd())
    try:
        config = load_scan_config(work_dir)
    except Exception:
        # Hook fail-safe contract: ignore malformed config and keep scanning.
        config = _EMPTY_CONFIG

    abs_path = file_path if os.path.isabs(file_path) else os.path.join(work_dir, file_path)
    real_path = os.path.realpath(abs_path)
    if real_path == work_dir or real_path.startswith(work_dir + os.sep):
        rel_posix = _norm_relpath(os.path.relpath(real_path, work_dir))
    else:
        rel_posix = _norm_relpath(file_path)

    if any(_match_glob(rel_posix, pat) for pat in config.exclude):
        return []

    active_rules: List[Rule] = []
    for r in rules_for(category):
        pats = config.rule_excludes.get(r.rule_id)
        if pats and any(_match_glob(rel_posix, pat) for pat in pats):
            continue
        active_rules.append(r)

    if not active_rules:
        return []

    gate_text = new_text
    if any(r.gate for r in active_rules):
        disk_text = _read_disk_text_for_gate(file_path, work_dir)
        if disk_text:
            gate_text = disk_text + "\n" + new_text

    hits, _ = scan_text_detailed(new_text, active_rules, gate_text=gate_text)
    return [r for r, _ in hits]


def _hook_report(input_data: dict) -> dict:
    """Hook protocol body: payload -> response dict ({} = silent no-op)."""
    tool_name = input_data.get('tool_name', '')
    if tool_name in NON_FILE_TOOLS:
        return {}

    tool_input = input_data.get('tool_input')
    if not isinstance(tool_input, dict):
        # 回归(R5):tool_input 为字符串/None 等畸形值时优雅降级,不得 AttributeError
        return {}

    # Codex apply_patch:补丁内可含多个文件,逐文件解析新增行
    sections = apply_patch_sections(tool_input)
    if not sections:
        file_path = tool_input.get('file_path', '')
        if not isinstance(file_path, str) or not file_path:
            return {}
        new_text = extract_new_text(tool_input)
        if not new_text:
            return {}
        sections = [(file_path, new_text)]

    blocks = []
    for file_path, new_text in sections:
        hits = scan_hook_snippet(file_path, new_text)
        if not hits:
            continue
        header = f"🔍 **Drogon API violations detected in `{os.path.basename(file_path)}`**"
        items = '\n'.join(f'- [{r.rule_id}] {r.message}' for r in hits)
        blocks.append(f"{header}\n\n{items}")

    if not blocks:
        return {}
    return {"systemMessage": "\n\n".join(blocks)}


def main():
    _utf8_stdio()
    # --scan 模式:独立扫描器(无钩子宿主 / CI),不走 stdin hook 协议
    if "--scan" in sys.argv[1:]:
        args = [a for a in sys.argv[1:] if a != "--scan"]
        strict = "--strict" in args
        args = [a for a in args if a != "--strict"]
        fmt = "human"
        if "--format" in args:
            i = args.index("--format")
            if i + 1 >= len(args):
                # 缺取值:给用法提示而不是 IndexError(回归来源:--format 作末位参数会崩溃)
                print("usage: posttooluse.py --scan [--format human|json] [--strict] PATH...",
                      file=sys.stderr)
                return 2
            fmt = args[i + 1]
            if fmt not in ("human", "json"):
                print(f"unknown --format value: {fmt} (expected human|json)", file=sys.stderr)
                return 2
            del args[i:i + 2]
        if not args:
            print("usage: posttooluse.py --scan [--format json] [--strict] PATH...", file=sys.stderr)
            return 2
        return scan_paths(args, fmt=fmt, strict=strict)

    try:
        input_data = json.load(sys.stdin)
    except (ValueError, IOError):
        print(json.dumps({}))
        return 0
    if not isinstance(input_data, dict):
        print(json.dumps({}))
        return 0

    # never-blocks 契约:钩子分支的任何未预期异常都必须降级为静默 no-op,
    # 而不是 traceback + 非零退出(回归 R5 的纵深兜底)。
    try:
        output = _hook_report(input_data)
    except Exception:
        output = {}
    print(json.dumps(output))
    return 0


if __name__ == '__main__':
    sys.exit(main())
