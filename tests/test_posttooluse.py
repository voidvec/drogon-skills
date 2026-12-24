"""Violation-scanner tests, now **rule-level**.

Every rule in hooks/posttooluse.py must have at least one positive fixture
(must match — guards against false negatives) and at least one negative
fixture (must NOT match — guards against false positives). A rule without a
negative fixture is a rule whose false positives nobody would notice, so the
suite fails if one is missing.

It also keeps the v0.1.0 regression guards: callback-variable naming freedom,
and case-sensitive C++ identifiers so isDone()/task.done never trigger done().

Run:  python -m pytest tests/test_posttooluse.py
"""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
HOOK = REPO_ROOT / "hooks" / "posttooluse.py"

spec = importlib.util.spec_from_file_location("posttooluse", HOOK)
ptu = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ptu)


# ---------------------------------------------------------------------------
# Rule-level fixtures: rule_id -> (positive, negative)
# ---------------------------------------------------------------------------

RULE_FIXTURES = {
    # C++ rules
    "CPP.001": (
        "void init() { FILTER_ADD(MyFilter); }",
        "app().registerFilter(std::make_shared<MyFilter>());",
    ),
    "CPP.002": (
        "ADD_MIDDLEWARE(Log);",
        "app().registerMiddleware(std::make_shared<Log>());",
    ),
    "CPP.003": (
        'METHOD_LIST_ADD(begin, "/ws", Get);',
        'WS_PATH_ADD("/ws", Get);',
    ),
    "CPP.004": (
        "auto c = app().createDbClient();",
        "app().addDbClient(conf);",
    ),
    "CPP.005": (
        "AsyncTask h() { auto r = co_await f(); }",
        "AsyncTask h() { try { auto r = co_await f(); } catch (...) {} }",
    ),
    "CPP.006": (
        "class M : public HttpMiddleware<M, false> { void invoke(...) { co_await x; } }",
        "class M : public HttpCoroMiddleware<M, false> { Task<HttpResponsePtr> invoke(...) { auto r = co_await next; } };",
    ),
    "CPP.007": (
        "auto r = client->sendRequest(req);",
        "client->sendRequest(req, [this](ReqResult r, HttpResponsePtr resp) {});",
    ),
    "CPP.008": (
        'auto &v = req->session()->operator[]("k");',
        'auto uid = req->session()->getOptional<int>("userId");',
    ),
    "CPP.009": (
        "void h(const HttpRequestPtr &req) { app().registerSyncAdvice(cb); }",
        "int main() { app().registerSyncAdvice(cb); app().run(); }",
    ),
    "CPP.010": (
        'auto resp = HttpResponse::newHttpJsonResponse(Json::Value({{"error", "unauthorized"}}));',
        'Json::Value body; body["error"] = "unauthorized"; '
        "auto resp = HttpResponse::newHttpJsonResponse(body);",
    ),
    "CPP.011": (
        "class ChatWS : public WebSocketController<ChatWS> { void handleNewMessage(...) { co_await f(); } };",
        "class ChatWS : public WebSocketCoroController<ChatWS> { Task<> handleNewMessageCoro(...) { co_await f(); } };",
    ),
    # CSP rules
    "CSP.001": ("<div>{{ name }}</div>", "<div>[[ name ]]</div>"),
    "CSP.002": ("<%raw%>x</%raw%>", "<%view header %>"),
    "CSP.003": ("<%viewpath a %>", "<%view header %>"),
    "CSP.004": ("<p>@@key@@</p>", "<%c++ auto v = @@; %>"),
    "CSP.005": ("<%extends base %>", "<%layout base %>"),
    "CSP.006": ("{% if ok %}y{% end %}", "{% key %}"),
    # Config rules
    "CFG.001": ('{"db_clients": [{"password": "x"}]}', '{"passwd": "x"}'),
    "CFG.002": (
        '{"db_clients": [{"username": "root"}]}',
        '{"redis_clients": [{"username": "acl_user"}]}',
    ),
    "CFG.003": ('{"ssl": "true"}', '{"ssl": true}'),
    # Test rules
    "TEST.001": ("TEST(P) { std::thread t([&]{ done(); }); }", "CHECK(task.isDone());"),
    "TEST.002": ("ASSERT_EQ(a, b);", "CHECK(x == 1);"),
    "TEST.003": ("auto c = app().createDbClient();", "app().addDbClient(conf);"),
}


def _rule(rule_id):
    for r in ptu.ALL_RULES:
        if r.rule_id == rule_id:
            return r
    raise AssertionError(f"unknown rule {rule_id}")


def test_every_rule_has_a_stable_unique_id():
    ids = [r.rule_id for r in ptu.ALL_RULES]
    assert len(ids) == len(set(ids)), f"duplicate rule_id: {ids}"
    for r in ptu.ALL_RULES:
        assert r.rule_id, "empty rule_id"
        assert r.severity in ("error", "warning"), f"{r.rule_id}: bad severity {r.severity}"
        assert r.guide, f"{r.rule_id}: missing guide (fix pointer to a skill)"


def test_every_rule_has_positive_and_negative_fixtures():
    """No rule may be shipped without both a positive and a negative fixture."""
    missing = sorted(set(r.rule_id for r in ptu.ALL_RULES) - set(RULE_FIXTURES))
    assert not missing, f"rules without fixtures (false positive/negative unguarded): {missing}"


@pytest.mark.parametrize("rule_id", sorted(RULE_FIXTURES))
def test_rule_matches_positive_fixture(rule_id):
    rule = _rule(rule_id)
    positive, _ = RULE_FIXTURES[rule_id]
    assert ptu.scan_text(positive, [rule]), f"{rule_id}: positive fixture did not match"


@pytest.mark.parametrize("rule_id", sorted(RULE_FIXTURES))
def test_rule_does_not_match_negative_fixture(rule_id):
    rule = _rule(rule_id)
    _, negative = RULE_FIXTURES[rule_id]
    hits = [h.rule_id for h in ptu.scan_text(negative, [rule])]
    assert not hits, f"{rule_id}: false positive on its negative fixture"


# ---------------------------------------------------------------------------
# v0.1.0 regression guards (cross-rule, not rule-specific)
# ---------------------------------------------------------------------------

CPP_NO_MATCH = [
    # Regression v0.1.0 §4.1: any callback variable name is legal now.
    ("cb naming is free", "std::function<void(const HttpResponsePtr &)> &&cb"),
    ("cbPtr naming", "auto cbPtr = std::make_shared<std::function<void(const HttpResponsePtr &)>>(std::move(cb));"),
    # Regression v0.1.0 §4.2: case-sensitive identifiers.
    ("isDone is not done()", "int ok = task.isDone();"),
    ("task.done is not done()", "bool x = task.done;"),
    ("sendRequestCoro is fine", "auto resp = co_await client->sendRequestCoro(req);"),
    ("Task<HttpResponsePtr> coroutine", "Task<HttpResponsePtr> h() { co_return resp; }"),
    ("normal middleware", "class M : public HttpMiddleware<M, false> { void invoke(const HttpRequestPtr &, NextCallback &&nCb, Callback &&mCb) { nCb(std::move(mCb)); } }"),
]


def test_cpp_rules_do_not_overmatch_legal_code():
    for label, code in CPP_NO_MATCH:
        hits = [h.rule_id for h in ptu.scan_text(code, ptu.CPP_RULES)]
        assert not hits, f"false positive: {label} -> {hits}"


def test_advice_registration_in_main_is_not_flagged():
    """CPP.009 must not fire on the correct pattern (register before run())."""
    legal = "int main() { app().registerSyncAdvice(cb); app().registerBeginningAdvice(cb2); app().run(); }"
    assert not ptu.scan_text(legal, [ _rule("CPP.009") ])


# 评审实测出的漏报：UB 写法换一种括号/空格形态就绕过规则，规则只认 `Json::Value({{`。
JSON_UB_SPELLINGS = [
    'Json::Value({{"k", "v"}})',
    'Json::Value ({{"k", "v"}})',
    'Json::Value({ { "k", "v" } })',
    'Json::Value{{"k", "v"}}',
    'drogon::Json::Value({{"k", "v"}})',
    'return Json::Value({{"error", "unauthorized"}});',
]


@pytest.mark.parametrize("snippet", JSON_UB_SPELLINGS)
def test_CPP010_fires_on_every_ub_spelling(snippet):
    """守卫方向:凡"用花括号列表构造 Json::Value"都是同一个 UB，换写法不得放行。"""
    assert ptu.scan_text(snippet, [_rule("CPP.010")]), f"UB 写法漏报: {snippet}"


def test_CPP010_does_not_fire_on_explicit_object_build():
    """正向对照:逐键赋值是唯一正确写法，规则不能顺手把它一起打死。"""
    legal = ('Json::Value body;\n'
             '  body["error"] = "unauthorized";\n'
             '  body["allowed"] = true;\n'
             '  callback(HttpResponse::newHttpJsonResponse(body));')
    assert not ptu.scan_text(legal, [_rule("CPP.010")])


def test_file_category_routing():
    cases = {
        "src/UserCtrl.cc": "cpp",
        "include/a.h": "cpp",
        "views/Home.csp": "csp",
        "config.json": "config",
        "conf/config.yaml": "config",
        "tests/test_login.cc": "test",
        "test/main.cc": "test",
        "src/util_test.cc": "test",
        "src/main.cc": "cpp",
        "docs/readme.md": None,
        "Cargo.toml": None,
        # 回归(C3):裸子串判定 `'test' in base` 曾把下列普通源文件判成测试文件,
        # 从而叠加 TEST_RULES 产生误报(title 里的 "test" 恰好出现)
        "src/latest.cc": "cpp",
        "src/contest.cc": "cpp",
        "src/greatest.cc": "cpp",
        "src/fastest.cc": "cpp",
        "src/attested.cc": "cpp",
        # 真正的测试文件仍须识别(CamelCase / 前后缀 / 根目录同名)
        "src/UserTest.cc": "test",
        "src/util_test.hpp": "test",
        "src/test_helper.cc": "test",
        "test.cc": "test",
        "src/mytest.cc": "cpp",
        # CamelCase 里 "Test" 出现在中间:必须仍然识别(精确化不能变成漏判)
        "src/MyTestSuite.cc": "test",
        "src/FooTestHelper.cc": "test",
    }
    for path, expected in cases.items():
        got = ptu.file_category(path)
        assert got == expected, f"{path}: expected {expected}, got {got}"


def test_test_category_does_not_leak_into_latest_cc():
    """latest.cc 既不能判为 test,也不能因此命中 TEST.001。"""
    assert ptu.file_category("src/latest.cc") == "cpp"
    hits = ptu.scan_text("CHECK(task.done);", ptu.rules_for("cpp"))
    assert not hits, f"cpp 规则集不该命中测试规则: {[h.rule_id for h in hits]}"


def test_test_category_inherits_cpp_rules():
    assert set(ptu.CPP_RULES) <= set(ptu.rules_for("test"))


# ---------------------------------------------------------------------------
# Hook protocol (stdin -> stdout) and scan contract
# ---------------------------------------------------------------------------


def _hook(payload: dict, env=None):
    p = subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def test_main_flow_reports_violations_with_rule_ids():
    data = _hook({
        "tool_name": "Write",
        "tool_input": {
            "file_path": "/tmp/bad.cc",
            "content": "auto c = app().createDbClient();\nFILTER_ADD(X);",
        },
    })
    msg = data["systemMessage"]
    assert "CPP.004" in msg and "CPP.001" in msg
    assert "bad.cc" in msg


def test_main_flow_ignores_non_file_tools():
    assert _hook({"tool_name": "Bash", "tool_input": {"command": "ls"}}) == {}


def test_main_flow_silent_on_clean_code():
    assert _hook({
        "tool_name": "Write",
        "tool_input": {"file_path": "/tmp/ok.cc", "content": "int main() { return 0; }"},
    }) == {}


def test_scan_json_contract_is_backward_compatible_superset(tmp_path):
    """--scan JSON must keep findings[].violations / total and add rules[] only."""
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "bad.cc").write_text(
        "void f() { FILTER_ADD(x); }\nauto c = app().createDbClient();\n", encoding="utf-8"
    )

    import os

    old = os.getcwd()
    os.chdir(tmp_path)
    try:
        r = subprocess.run(
            [sys.executable, str(HOOK), "--scan", "--format", "json", "."],
            capture_output=True, text=True, encoding="utf-8", shell=False,
        )
    finally:
        os.chdir(old)

    assert r.returncode == 0, r.stderr
    data = json.loads(r.stdout)
    # 既有契约
    assert data["total"] == 2
    finding = data["findings"][0]
    assert set(finding) >= {"file", "violations", "rules"}
    assert isinstance(finding["violations"], list) and all(isinstance(v, str) for v in finding["violations"])
    # 增量契约
    rule_ids = {x["rule_id"] for x in finding["rules"]}
    assert rule_ids == {"CPP.001", "CPP.004"}
    for x in finding["rules"]:
        assert set(x) >= {"rule_id", "severity", "guide", "line"}
        assert isinstance(x["line"], int) and x["line"] >= 1


def test_scan_format_missing_value_is_graceful():
    """回归(C5):`--scan --format`(缺取值)曾抛 IndexError + traceback。"""
    r = subprocess.run(
        [sys.executable, str(HOOK), "--scan", "--format"],
        capture_output=True, text=True, encoding="utf-8", cwd=str(REPO_ROOT),
    )
    assert r.returncode == 2, f"expected exit 2, got {r.returncode}"
    combined = r.stdout + r.stderr
    assert "Traceback" not in combined and "IndexError" not in combined
    assert "usage" in combined.lower()


def test_scan_rejects_unknown_format_value():
    r = subprocess.run(
        [sys.executable, str(HOOK), "--scan", "--format", "xml", "."],
        capture_output=True, text=True, encoding="utf-8", cwd=str(REPO_ROOT),
    )
    assert r.returncode == 2
    assert "xml" in (r.stdout + r.stderr)


def test_scan_json_error_path_emits_json(tmp_path):
    """回归(H4):错误路径也必须遵守 --format json 契约(新增 error 字段,纯增量)。"""
    workspace = tmp_path / "ws"
    workspace.mkdir()
    r = subprocess.run(
        [sys.executable, str(HOOK), "--scan", "--format", "json", ".."],
        capture_output=True, text=True, encoding="utf-8", cwd=str(workspace),
    )
    assert r.returncode == 2, r.stderr
    data = json.loads(r.stdout)  # 必须是合法 JSON
    assert "error" in data and data["error"]
    assert data["findings"] == [] and data["total"] == 0


# ---------------------------------------------------------------------------
# 回归(第三轮):stdin 编码 / 畸形输入 / Codex apply_patch(R3/P1/R5)
# ---------------------------------------------------------------------------

_APPLY_PATCH_PAYLOAD = {
    "tool_name": "apply_patch",
    "tool_input": {
        "command": (
            "*** Begin Patch\n"
            "*** Update File: src/UserCtrl.cc\n"
            "@@\n"
            "+void f() { FILTER_ADD(x); }\n"
            "*** End Patch\n"
        )
    },
}


def test_invalid_stdin_byte_is_graceful_and_still_scans():
    """回归(P1):stdin 以严格解码读取时,0x81 对 UTF-8(及 cp1252)都是非法
    字节,曾让 json.load 抛 UnicodeDecodeError → traceback + rc=1。

    用 PYTHONIOENCODING=utf-8:strict 强制复现(不依赖各平台 locale),修复
    (stdin 以 utf-8+replace 重配置)后应优雅降级,且替换符不影响 FILTER_ADD
    命中 —— 降级 ≠ 放弃扫描。
    """
    payload = (
        b'{"tool_name": "Write", "tool_input": {"file_path": "a.cc", '
        b'"content": "// \x81 FILTER_ADD(x);"}}'
    )
    r = subprocess.run(
        [sys.executable, str(HOOK)],
        input=payload,
        capture_output=True,
        env=dict(os.environ, PYTHONIOENCODING="utf-8:strict"),
        cwd=str(REPO_ROOT),
    )
    out = (r.stdout or b"").decode("utf-8", "replace") + (r.stderr or b"").decode("utf-8", "replace")
    assert r.returncode == 0, "P1 复发: rc=%s\n%s" % (r.returncode, out)
    assert "Traceback" not in out, out
    data = json.loads(out[out.index("{"):])
    assert "CPP.001" in data.get("systemMessage", ""), f"降级后未继续扫描: {data}"




def test_malformed_tool_input_is_graceful():
    """回归(R5):tool_input 非 dict 曾 AttributeError → traceback + rc=1。"""
    assert _hook({"tool_name": "Write"}) == {}
    assert _hook({"tool_name": "Write", "tool_input": None}) == {}
    r = subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps({"tool_name": "Edit", "tool_input": "oops"}),
        capture_output=True, text=True, encoding="utf-8", cwd=str(REPO_ROOT),
    )
    assert r.returncode == 0, r.stderr + r.stdout
    assert "Traceback" not in (r.stderr + r.stdout)
    assert json.loads(r.stdout) == {}


def test_malformed_edits_list_is_graceful():
    """回归(R5):edits 为字符串数组(畸形)不得崩溃。"""
    assert _hook({
        "tool_name": "MultiEdit",
        "tool_input": {"file_path": "x.cc", "edits": ["not-a-dict"]},
    }) == {}


def test_unknown_tool_with_file_payload_is_scanned():
    """回归(R3):白名单改黑名单后,携带 file_path/content 的未知编辑类工具也要被扫。"""
    data = _hook({
        "tool_name": "search_replace",
        "tool_input": {"file_path": "x.cc", "content": "void f() { FILTER_ADD(x); }"},
    })
    assert "CPP.001" in data.get("systemMessage", ""), "未知编辑工具未被扫描"


def test_known_non_file_tools_stay_silent():
    """回归(R3):黑名单内的非文件工具必须秒退,避免无谓扫描。"""
    for tool in ("Bash", "read_file", "web_search", "list_dir"):
        assert _hook({"tool_name": tool, "tool_input": {"command": "FILTER_ADD(x)"}}) == {}


def test_apply_patch_payload_is_scanned():
    """回归(R3):Codex 的 canonical 工具名是 apply_patch(官方 hook_names.rs),
    payload 为 {"command": <patch 文本>};扫描器必须解析补丁新增行,而非空转。"""
    data = _hook(_APPLY_PATCH_PAYLOAD)
    msg = data.get("systemMessage", "")
    assert "CPP.001" in msg, f"apply_patch 补丁新增行未被扫描: {data}"
    assert "UserCtrl.cc" in msg, "未能从 Update File 头解析出文件名"


def test_apply_patch_clean_patch_is_silent():
    assert _hook({
        "tool_name": "apply_patch",
        "tool_input": {"command": (
            "*** Begin Patch\n*** Update File: src/Ok.cc\n"
            "@@\n+int main() { return 0; }\n*** End Patch\n")},
    }) == {}


# ---------------------------------------------------------------------------
# 回归(第三轮 R6):CFG 规则必须同时覆盖 JSON 与 YAML 两种形态
# ---------------------------------------------------------------------------

YAML_POSITIVES = {
    "CFG.001": "db_clients:\n  - password: secret\n",
    "CFG.002": "db_clients:\n  - username: root\n",
    "CFG.003": "listeners:\n  - ssl: \"true\"\n",
}
YAML_NEGATIVES = {
    "CFG.001": "db_clients:\n  - passwd: secret\n",
    "CFG.002": "db_clients:\n  - user: root\n",
    "CFG.003": "listeners:\n  - ssl: true\n",
}


@pytest.mark.parametrize("rule_id", sorted(YAML_POSITIVES))
def test_cfg_rules_match_yaml_form(rule_id):
    """回归(R6):三条 CFG 规则此前全要求双引号键,YAML 配置整体漏报。"""
    rule = _rule(rule_id)
    assert ptu.scan_text(YAML_POSITIVES[rule_id], [rule]), f"{rule_id}: YAML 形态未匹配"


@pytest.mark.parametrize("rule_id", sorted(YAML_NEGATIVES))
def test_cfg_rules_yaml_negatives(rule_id):
    rule = _rule(rule_id)
    hits = [h.rule_id for h in ptu.scan_text(YAML_NEGATIVES[rule_id], [rule])]
    assert not hits, f"{rule_id}: YAML 负例误报 {hits}"


def test_yaml_config_scan_end_to_end(tmp_path):
    """端到端:conf/config.yaml 里的 password/username 必须被 --scan 抓到。"""
    (tmp_path / "conf").mkdir()
    (tmp_path / "conf" / "config.yaml").write_text(
        "db_clients:\n  - password: secret\n    username: root\n", encoding="utf-8"
    )
    import os

    old = os.getcwd()
    os.chdir(tmp_path)
    try:
        r = subprocess.run(
            [sys.executable, str(HOOK), "--scan", "--format", "json", "."],
            capture_output=True, text=True, encoding="utf-8",
        )
    finally:
        os.chdir(old)
    assert r.returncode == 0, r.stderr
    data = json.loads(r.stdout)
    ids = {x["rule_id"] for fnd in data["findings"] for x in fnd["rules"]}
    assert {"CFG.001", "CFG.002"} <= ids, f"YAML 配置漏报: {data}"


# ---------------------------------------------------------------------------
# 回归(第三轮批次④ L6):CPP.007 具名 timeout 重载 / CSP.001 跨行 {{ }}
# ---------------------------------------------------------------------------

# (rule_id, code) 用例表:正例=必须命中,负例=必须不命中
L6_POSITIVES = [
    # timeout 是变量而非数字字面量的同步重载(HttpClient.h:130 同一死锁断言)
    ("CPP.007", "auto r = client->sendRequest(req, kTimeout);"),
    # 裸名 timeout/TIMEOUT 也是常见写法,前缀强制会漏(评审补漏)
    ("CPP.007", "auto r = client->sendRequest(req, timeout);"),
    ("CPP.007", "auto r = client->sendRequest(req, TIMEOUT);"),
    # 数字字面量与十六进制支
    ("CPP.007", "auto r = client->sendRequest(req, 5.0);"),
    ("CPP.007", "auto r = client->sendRequest(req, 0x1F);"),
    # Jinja 风格 {{ }} 换行书写,行内正则漏检
    ("CSP.001", "<div>\n  {{\n    user.name\n  }}\n</div>"),
]
L6_NEGATIVES = [
    # 异步重载(callback 第二参)永远不得被 CPP.007 抓
    ("CPP.007", "client->sendRequest(req, [this](ReqResult r, const HttpResponsePtr &resp) { cb(r, resp); });"),
    # 三参异步重载 (req, cb, timeout) 同样不得误报
    ("CPP.007", "client->sendRequest(req, [this](ReqResult r) { cb(r); }, kTimeout);"),
    # 正确的 CSP 输出语法跨行不得误报
    ("CSP.001", "<div>\n  [[\n    user.name\n  ]]\n</div>"),
]


@pytest.mark.parametrize("rule_id,code", L6_POSITIVES, ids=[f"{r}-pos{i}" for i, (r, _) in enumerate(L6_POSITIVES)])
def test_l6_rules_close_reported_gaps(rule_id, code):
    """回归(L6):CPP.007 漏 `sendRequest(req, timeoutVar)`;CSP.001 漏跨行 `{{ }}`。"""
    rule = _rule(rule_id)
    assert ptu.scan_text(code, [rule]), f"{rule_id}: L6 缺口复发,正例未匹配: {code!r}"


@pytest.mark.parametrize("rule_id,code", L6_NEGATIVES, ids=[f"{r}-neg{i}" for i, (r, _) in enumerate(L6_NEGATIVES)])
def test_l6_fix_keeps_negatives_clean(rule_id, code):
    """守卫方向:补漏不得把异步重载 / 合法跨行 `[[ ]]` 一并卷入误报。"""
    rule = _rule(rule_id)
    hits = [h.rule_id for h in ptu.scan_text(code, [rule])]
    assert not hits, f"{rule_id}: 修复引入误报 {hits}: {code!r}"


# ---------------------------------------------------------------------------
# 回归(第四轮 F1):L6 新正则病态输入二次回溯(ReDoS)
# ---------------------------------------------------------------------------

PATHOLOGICAL = [
    # 280KB 无闭合括号的锚点串:主代理实测旧正则 42.1s
    ("CPP.007", "->sendRequest(" * 20000),
    # 100KB 连排 `{{`:旧正则 61.5s
    ("CSP.001", "{{" * 50000),
]


@pytest.mark.parametrize("rule_id,evil", PATHOLOGICAL, ids=[f"{r}-redos" for r, _ in PATHOLOGICAL])
def test_regexes_survive_pathological_input(rule_id, evil):
    """第四轮 F1:钩子在每次 Edit 与 --scan/CI 里跑,病态文件不得把匹配拖成秒级。

    旧形态 `[^)]+` / `[^}]|(?!})` 放行同类括号,每个锚点位 O(n) 回溯 → O(n²)。
    上界化(内容类同时排除 `(`/`{`)后每锚点 O(锚距)。"""
    import time

    rule = _rule(rule_id)
    t0 = time.monotonic()
    hits = [h.rule_id for h in ptu.scan_text(evil, [rule])]
    dt = time.monotonic() - t0
    assert not hits, f"{rule_id}: 病态输入误报 {hits}"
    assert dt < 1.0, f"{rule_id} ReDoS 复发: {dt:.1f}s (预算 1s)"


# ---------------------------------------------------------------------------
# 回归(第三轮批次④ L4):--scan 直用模式的项目内符号链接逃逸
# ---------------------------------------------------------------------------


def _mk_symlink(target, link):
    try:
        os.symlink(str(target), str(link))
    except (OSError, NotImplementedError):
        pytest.skip("需要符号链接权限(Windows 开发者模式/管理员)")


def test_escapes_workspace_guard_local(tmp_path):
    """L4 守卫核心可在本地验证(不依赖符号链接特权):realpath 落在工作区外即逃逸。

    符号链接逃逸最终表现为 open(f) 跟随链接读到工作区外的 realpath,故守卫的
    判定单元就是'文件真实路径是否在工作区内'。本用例直接撞这层判定:
    工作区内文件 → 不逃逸;工作区外文件 → 逃逸。CI 上的端到端符号链接用例
    (test_scan_skips_symlink_pointing_outside_workspace)进一步验证 scan 会跳过它。
    """
    ws = tmp_path / "ws"
    ws.mkdir()
    inside = ws / "a.cc"
    inside.write_text("void f() { FILTER_ADD(x); }\n", encoding="utf-8")
    outside = tmp_path / "b.cc"
    outside.write_text("void f() { FILTER_ADD(x); }\n", encoding="utf-8")
    cwd = os.path.realpath(str(ws))

    assert not ptu._escapes_workspace(str(inside), cwd), "工作区内文件被误判为逃逸"
    assert ptu._escapes_workspace(str(outside), cwd), "工作区外文件未被判为逃逸(守卫失效)"


def test_scan_skips_symlink_pointing_outside_workspace(tmp_path):
    """回归(L4):顶层参数 realpath 预检盖不住**目录内**指向外部的文件符号链接,
    open() 会跟随链接读项目外内容,绕过'防任意路径读取'护栏。"""
    proj = tmp_path / "proj"
    proj.mkdir()
    outside = tmp_path / "outside.cc"
    outside.write_text("void f() { FILTER_ADD(x); }\n", encoding="utf-8")
    _mk_symlink(outside, proj / "link.cc")

    old = os.getcwd()
    os.chdir(proj)
    try:
        r = subprocess.run(
            [sys.executable, str(HOOK), "--scan", "--format", "json", "."],
            capture_output=True, text=True, encoding="utf-8",
        )
    finally:
        os.chdir(old)
    assert r.returncode == 0, r.stderr
    data = json.loads(r.stdout)
    assert data["total"] == 0, f"L4 复发: 项目外符号链接目标被读取 → {data}"


def test_scan_still_reads_symlink_pointing_inside_workspace(tmp_path):
    """L4 正向对照:修复方向是'出界才跳过',项目内符号链接仍须正常扫描。"""
    proj = tmp_path / "proj2"
    (proj / "src").mkdir(parents=True)
    real = proj / "src" / "bad.cc"
    real.write_text("void f() { FILTER_ADD(x); }\n", encoding="utf-8")
    _mk_symlink(real, proj / "link.cc")

    old = os.getcwd()
    os.chdir(proj)
    try:
        r = subprocess.run(
            [sys.executable, str(HOOK), "--scan", "--format", "json", "."],
            capture_output=True, text=True, encoding="utf-8",
        )
    finally:
        os.chdir(old)
    assert r.returncode == 0, r.stderr
    data = json.loads(r.stdout)
    # 真身(src/bad.cc)与项目内链接(link.cc)realpath 都在工作区内 → 双双照扫,
    # 各命中一次 = 2(硬链接本地实证;此前断言 1 会在 ubuntu CI 必红)。
    assert data["total"] == 2, f"项目内符号链接被误杀(应照扫): {data}"
    files = {f["file"].replace("\\", "/") for f in data["findings"]}
    assert files == {"link.cc", "src/bad.cc"}, f"扫描文件集不符: {files}"


# ---------------------------------------------------------------------------
# 回归(基线内事实错误 B1/B2/B3, v1.9.13 实证):
#   - redis_clients 的 `username` 是 Redis 6.0 ACL 的**正确键名**
#     (ConfigLoader.cc:614 `client.get("username", "")`),CFG.002 此前对所有
#     配置文件一刀切判 error 并让人改成 `user`——照做会静默丢掉 ACL 用户名。
#   - `password` 是 `passwd` 为空时的**合法回退键**(ConfigLoader.cc:551-556
#     与 614-619),判 error 并把可用配置说成错误,属过度。
#   - `Session::operator[]` **不存在**(Session.h 无该运算符),CPP.008 的
#     消息把它描述成"返回 std::any& 可用但危险",前提不成立。
# ---------------------------------------------------------------------------

CFG002_JSON_POSITIVES = [
    '{"db_clients": [{"username": "root"}]}',
    '{"db_clients": [{"user": "a", "username": "root"}]}',
]
CFG002_YAML_POSITIVES = [
    "db_clients:\n  - username: root\n",
    "db_clients:\n  - name: default\n    username: root\n",
]
# 合法形态:Redis ACL 用户名必须原样保留,不得报 error。
CFG002_NEGATIVES = [
    '{"redis_clients": [{"username": "acl_user", "passwd": "x"}]}',
    "redis_clients:\n  - username: acl_user\n    passwd: x\n",
    # 混合配置:db 用正确键名 user,redis 用 username —— 一条都不该报
    (
        '{"db_clients": [{"user": "app", "passwd": "x"}],'
        ' "redis_clients": [{"username": "acl_user", "passwd": "x"}]}'
    ),
]


@pytest.mark.parametrize(
    "data", sorted(CFG002_JSON_POSITIVES + CFG002_YAML_POSITIVES)
)
def test_cfg002_flags_username_only_in_db_clients(data):
    rule = _rule("CFG.002")
    assert ptu.scan_text(data, [rule]), f"db_clients 段的 username 漏报: {data}"


@pytest.mark.parametrize("data", sorted(CFG002_NEGATIVES))
def test_cfg002_does_not_flag_redis_username(data):
    """回归:B1 —— redis ACL 的 username 是正确键名,误报会诱导用户改坏配置。"""
    rule = _rule("CFG.002")
    hits = [h.rule_id for h in ptu.scan_text(data, [rule])]
    assert not hits, f"redis_clients 段的合法 username 被误报: {data} -> {hits}"


def test_cfg002_message_names_the_redis_exception():
    msg = _rule("CFG.002").message
    assert "redis" in msg.lower() and "username" in msg, (
        f"CFG.002 消息必须讲清 redis 例外,现为: {msg}"
    )


def test_cfg001_is_warning_because_password_is_a_valid_fallback():
    """回归:B2 —— password 是 passwd 为空时的回退键,合法但非首选。"""
    rule = _rule("CFG.001")
    assert rule.severity == "warning", (
        f"password 是合法回退键,不应判 error(现 severity={rule.severity})"
    )
    assert "fallback" in rule.message.lower() or "passwd" in rule.message


def test_cpp008_message_does_not_pretend_the_api_exists():
    """回归:B3 —— Session 没有 operator[],不能说成"存在但危险"。"""
    msg = _rule("CPP.008").message
    assert "does not exist" in msg.lower() or "no operator" in msg.lower(), (
        f"CPP.008 消息仍把不存在的 API 描述成可用: {msg}"
    )


def test_cfg002_mixed_yaml_config_end_to_end_is_silent(tmp_path):
    """端到端:混合配置(db 正确 + redis ACL)整份文件必须零命中。"""
    (tmp_path / "conf").mkdir()
    (tmp_path / "conf" / "config.yaml").write_text(
        "db_clients:\n  - user: app\n    passwd: secret\n"
        "redis_clients:\n  - username: acl_user\n    passwd: secret\n",
        encoding="utf-8",
    )
    old = os.getcwd()
    os.chdir(tmp_path)
    try:
        r = subprocess.run(
            [sys.executable, str(HOOK), "--scan", "--format", "json", "."],
            capture_output=True, text=True, encoding="utf-8",
        )
    finally:
        os.chdir(old)
    assert r.returncode == 0, r.stderr
    data = json.loads(r.stdout)
    ids = {x["rule_id"] for fnd in data["findings"] for x in fnd["rules"]}
    assert "CFG.002" not in ids, f"合法混合配置被误报: {data}"


# CFG.002 的分段窗口必须有上界:重复锚点(第四轮 F1 的教训同款)不得拖成秒级。
# 独立 parametrize —— 追加进 PATHOLOGICAL 已在导入期展开,不会被收集。
CFG002_PATHOLOGICAL = [
    ('{"db_clients": [' * 20000),
    ("db_clients:\n" * 20000),
]


@pytest.mark.parametrize(
    "evil", sorted(CFG002_PATHOLOGICAL), ids=["json-anchor-repeat", "yaml-anchor-repeat"]
)
def test_cfg002_survives_pathological_anchor_repeats(evil):
    import time

    rule = _rule("CFG.002")
    t0 = time.monotonic()
    hits = [h.rule_id for h in ptu.scan_text(evil, [rule])]
    dt = time.monotonic() - t0
    assert not hits, f"CFG.002 病态输入误报 {hits}"
    assert dt < 1.0, f"CFG.002 ReDoS: {dt:.1f}s (预算 1s)"


# ---------------------------------------------------------------------------
# Phase 1 FP governance — Batch 1: L0 pruning, TEST.002 gtest gate, line numbers
# ---------------------------------------------------------------------------


def _run_scan(cwd: Path, *extra_args: str):
    return subprocess.run(
        [sys.executable, str(HOOK), "--scan", *extra_args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def _run_hook(cwd: Path, payload: dict):
    return subprocess.run(
        [sys.executable, str(HOOK)],
        cwd=str(cwd),
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def test_p1_01_worktrees_pruned_and_escape_hatches(tmp_path):
    """#1: .worktrees 被剪枝;显式传文件或在点目录内 scan . 仍报(防 FN 逃生口)。"""
    wt = tmp_path / ".worktrees" / "w1"
    wt.mkdir(parents=True)
    f = wt / "x.cc"
    f.write_text("void f() { FILTER_ADD(A); }\n", encoding="utf-8")

    r = _run_scan(tmp_path, "--format", "json", ".")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["total"] == 0

    # 正向对照 1:显式文件参数永不被剪
    r_file = _run_scan(tmp_path, "--format", "json", ".worktrees/w1/x.cc")
    assert r_file.returncode == 0, r_file.stderr
    assert json.loads(r_file.stdout)["total"] == 1

    # 正向对照 2:cwd 本身位于点目录内时 scan . 不剪 root 自身
    r_dot = _run_scan(wt, "--format", "json", ".")
    assert r_dot.returncode == 0, r_dot.stderr
    assert json.loads(r_dot.stdout)["total"] == 1


def test_p1_02_dotdir_github_pruned_and_explicit_file_scanned(tmp_path):
    """#2: .github 点目录剪枝;显式文件参数仍报。"""
    wf = tmp_path / ".github" / "workflows"
    wf.mkdir(parents=True)
    (wf / "release.yml").write_text('env:\n  password: secret\n', encoding="utf-8")

    r = _run_scan(tmp_path, "--format", "json", ".")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["total"] == 0

    r_exp = _run_scan(tmp_path, "--format", "json", ".github/workflows/release.yml")
    assert r_exp.returncode == 0, r_exp.stderr
    data = json.loads(r_exp.stdout)
    assert data["total"] == 1
    assert data["findings"][0]["rules"][0]["rule_id"] == "CFG.001"


def test_p1_03_04_05_config_rules_keep_reporting_without_feature_gate(tmp_path):
    """#3/#4/#5: 真实 config.json、openapi.yaml、helm values.yaml 一期均照常报告。"""
    (tmp_path / "config.json").write_text(
        '{"db_clients": [{"user": "u", "password": "p"}]}\n', encoding="utf-8"
    )
    (tmp_path / "openapi.yaml").write_text('components:\n  password: string\n', encoding="utf-8")
    helm = tmp_path / "helm"
    helm.mkdir()
    (helm / "values.yaml").write_text('env:\n  ssl: "true"\n', encoding="utf-8")

    r = _run_scan(tmp_path, "--format", "json", ".")
    assert r.returncode == 0, r.stderr
    data = json.loads(r.stdout)
    by_file = {
        fnd["file"].replace("\\", "/"): [x["rule_id"] for x in fnd["rules"]]
        for fnd in data["findings"]
    }
    assert "CFG.001" in by_file["config.json"]
    assert "CFG.001" in by_file["openapi.yaml"]
    assert "CFG.003" in by_file["helm/values.yaml"]


def test_p1_06_07_gtest_gate_only_skips_test002(tmp_path):
    """#6/#7: gtest 头仅跳过 TEST.002(不跳过 CPP/其他 TEST 规则);无 gtest 头仍报 TEST.002。"""
    gt_dir = tmp_path / "libs" / "g" / "test"
    gt_dir.mkdir(parents=True)
    (gt_dir / "GTest.cc").write_text(
        "#include <gtest/gtest.h>\n"
        "TEST(A, B) {\n"
        "  ASSERT_EQ(1, 1);\n"
        "  FILTER_ADD(Bad);\n"
        "}\n",
        encoding="utf-8",
    )

    dt_dir = tmp_path / "tests" / "d"
    dt_dir.mkdir(parents=True)
    (dt_dir / "T.cc").write_text(
        "#include <drogon/drogon_test.h>\n"
        "DROGON_TEST(X) {\n"
        "  ASSERT_EQ(1, 1);\n"
        "}\n",
        encoding="utf-8",
    )

    r = _run_scan(tmp_path, "--format", "json", ".")
    assert r.returncode == 0, r.stderr
    by_file = {
        fnd["file"].replace("\\", "/"): [x["rule_id"] for x in fnd["rules"]]
        for fnd in json.loads(r.stdout)["findings"]
    }
    assert "TEST.002" not in by_file["libs/g/test/GTest.cc"]
    assert "CPP.001" in by_file["libs/g/test/GTest.cc"]
    assert "TEST.002" in by_file["tests/d/T.cc"]


def test_p1_08_15_cpp007_in_tests_stays_error_and_strict_exits_1(tmp_path):
    """#8/#15: tests 路径下 CPP.007 仍为 error,--strict 遇任一 finding 仍 exit 1。"""
    tdir = tmp_path / "tests" / "int"
    tdir.mkdir(parents=True)
    (tdir / "T.cc").write_text(
        "void f() { client->sendRequest(req, kTimeout); }\n", encoding="utf-8"
    )

    r = _run_scan(tmp_path, "--format", "json", "--strict", ".")
    assert r.returncode == 1
    data = json.loads(r.stdout)
    rule = data["findings"][0]["rules"][0]
    assert rule["rule_id"] == "CPP.007"
    assert rule["severity"] == "error"


def test_p1_13_line_numbers_in_human_and_json(tmp_path):
    """#13: human 输出含 line N,JSON rules[].line 为 1 起整数。"""
    (tmp_path / "values.yaml").write_text(
        "a: 1\nb: 2\nssl: \"true\"\n", encoding="utf-8"
    )

    r_json = _run_scan(tmp_path, "--format", "json", ".")
    assert r_json.returncode == 0, r_json.stderr
    rule = json.loads(r_json.stdout)["findings"][0]["rules"][0]
    assert rule["rule_id"] == "CFG.003"
    assert rule["line"] == 3

    r_human = _run_scan(tmp_path, "--format", "human", ".")
    assert r_human.returncode == 0, r_human.stderr
    assert "[CFG.003] (error) line 3:" in r_human.stdout


def test_p1_14_hook_mode_gtest_gate_uses_disk_and_degrades_safely(tmp_path):
    """#14: hook 模式对磁盘全文求值 gtest 门;磁盘不存在时退化为仅新增文本、不抛。"""
    tdir = tmp_path / "tests"
    tdir.mkdir()
    gt = tdir / "MyTest.cc"
    gt.write_text("#include <gtest/gtest.h>\nTEST(A, B) {}\n", encoding="utf-8")

    # 磁盘有 gtest 头,Edit 仅新增 ASSERT_TRUE -> 不告警
    r1 = _run_hook(
        tmp_path,
        {
            "tool_name": "Edit",
            "tool_input": {
                "file_path": str(gt),
                "new_string": "ASSERT_TRUE(ok);",
            },
        },
    )
    assert r1.returncode == 0, r1.stderr
    assert json.loads(r1.stdout) == {}

    # 磁盘文件不存在 -> 退化为仅新增文本求值,仍报 TEST.002 且不抛异常
    missing = tdir / "DoesNotExistTest.cc"
    r2 = _run_hook(
        tmp_path,
        {
            "tool_name": "Edit",
            "tool_input": {
                "file_path": str(missing),
                "new_string": "ASSERT_TRUE(ok);",
            },
        },
    )
    assert r2.returncode == 0, r2.stderr
    out2 = json.loads(r2.stdout)
    assert "TEST.002" in out2.get("systemMessage", "")


def test_p1_16_exact_prune_and_root_only_dirs_guard_fn(tmp_path):
    """#16: builder/ 以及深层 src/target/、src/out/ 不得被剪;根一级 target/ 与 cmake-build-debug/ 被剪。"""
    for rel in ("builder/a.cc", "src/target/b.cc", "src/out/c.cc", "target/gen.cc", "cmake-build-debug/gen.cc"):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("void f() { FILTER_ADD(X); }\n", encoding="utf-8")

    r = _run_scan(tmp_path, "--format", "json", ".")
    assert r.returncode == 0, r.stderr
    files = {fnd["file"].replace("\\", "/") for fnd in json.loads(r.stdout)["findings"]}
    assert files == {"builder/a.cc", "src/target/b.cc", "src/out/c.cc"}


def test_p1_21_commented_gtest_include_does_not_trigger_gate(tmp_path):
    """#21: 注释中的 #include <gtest/gtest.h> 不得触发 gtest 门(行首锚点防 FN)。"""
    tdir = tmp_path / "tests"
    tdir.mkdir()
    (tdir / "MigratedTest.cc").write_text(
        "// migrated from #include <gtest/gtest.h> to drogon_test\n"
        "#include <drogon/drogon_test.h>\n"
        "DROGON_TEST(M) { ASSERT_EQ(1, 1); }\n",
        encoding="utf-8",
    )

    r = _run_scan(tmp_path, "--format", "json", ".")
    assert r.returncode == 0, r.stderr
    ids = {x["rule_id"] for fnd in json.loads(r.stdout)["findings"] for x in fnd["rules"]}
    assert "TEST.002" in ids


# ---------------------------------------------------------------------------
# Phase 1 FP governance — Batch 2 & 3: inline markers, .drogonscan.json,
# MultiEdit newline safety, CPP.007 guidance, Antigravity hook sync
# ---------------------------------------------------------------------------


def test_p1_09_inline_ignore_same_line_and_isolation(tmp_path):
    """#9: 行内标记抑制对应规则且 suppressed+1;同文件其他规则不受影响。"""
    (tmp_path / "main.cc").write_text(
        "void f() {\n"
        "  client->sendRequest(req, kTimeout); // drogon-scan-ignore: CPP.007\n"
        "  FILTER_ADD(Bad);\n"
        "}\n",
        encoding="utf-8",
    )

    r_json = _run_scan(tmp_path, "--format", "json", ".")
    assert r_json.returncode == 0, r_json.stderr
    data = json.loads(r_json.stdout)
    assert data["suppressed"] == 1
    ids = [x["rule_id"] for x in data["findings"][0]["rules"]]
    assert ids == ["CPP.001"]

    r_human = _run_scan(tmp_path, "--format", "human", ".")
    assert r_human.returncode == 0, r_human.stderr
    assert "suppressed by inline markers: 1" in r_human.stdout


def test_p1_10_inline_ignore_next_line_strict_and_wrong_id(tmp_path):
    """#10: -next-line 严格作用于紧邻下一行;插空行或 ID 不匹配均不抑制。"""
    (tmp_path / "a.yaml").write_text(
        "# drogon-scan-ignore-next-line: CFG.003\n"
        'ssl: "true"\n',
        encoding="utf-8",
    )
    (tmp_path / "b.yaml").write_text(
        "# drogon-scan-ignore-next-line: CFG.003\n"
        "\n"
        'ssl: "true"\n',
        encoding="utf-8",
    )
    (tmp_path / "c.yaml").write_text(
        "# drogon-scan-ignore-next-line: CPP.001\n"
        'ssl: "true"\n',
        encoding="utf-8",
    )
    (tmp_path / "d.yaml").write_text(
        '# drogon-scan-ignore: *\nssl: "true"\n',
        encoding="utf-8",
    )

    r = _run_scan(tmp_path, "--format", "json", ".")
    assert r.returncode == 0, r.stderr
    data = json.loads(r.stdout)
    assert data["suppressed"] == 1
    files = {fnd["file"].replace("\\", "/") for fnd in data["findings"]}
    assert files == {"b.yaml", "c.yaml", "d.yaml"}


def test_p1_11_config_top_level_exclude_and_counts(tmp_path):
    """#11: 顶层 config exclude 命中文件与 dir/**;JSON 与 human 计数一致。"""
    (tmp_path / ".drogonscan.json").write_text(
        json.dumps({"exclude": ["deploy/helm/**", "openapi.yaml"]}),
        encoding="utf-8",
    )
    helm = tmp_path / "deploy" / "helm"
    helm.mkdir(parents=True)
    (helm / "values.yaml").write_text('ssl: "true"\n', encoding="utf-8")
    (tmp_path / "openapi.yaml").write_text("password: secret\n", encoding="utf-8")
    (tmp_path / "config.yaml").write_text("password: secret\n", encoding="utf-8")

    r_json = _run_scan(tmp_path, "--format", "json", ".")
    assert r_json.returncode == 0, r_json.stderr
    data = json.loads(r_json.stdout)
    assert data["excluded_files"] == 2
    assert data["rule_exclusions"] == 0
    files = {fnd["file"].replace("\\", "/") for fnd in data["findings"]}
    assert files == {"config.yaml"}

    r_human = _run_scan(tmp_path, "--format", "human", ".")
    assert r_human.returncode == 0, r_human.stderr
    assert "excluded by config: 2 file(s), 0 rule-file skip(s)" in r_human.stdout


@pytest.mark.parametrize(
    "raw_cfg, expected_substr",
    [
        ("{bad json", "invalid .drogonscan.json"),
        (json.dumps({"unknown_top": []}), "unknown top-level key"),
        (json.dumps({"rules": {"CPP.999": {"exclude": ["a.cc"]}}}), "unknown rule_id"),
        (json.dumps({"rules": {"CPP.007": {"severity": "warning"}}}), "unknown key"),
        (json.dumps({"exclude": [123]}), "non-empty string"),
    ],
    ids=["invalid-json", "unknown-top-key", "unknown-rule-id", "unknown-rule-subkey", "bad-type"],
)
def test_p1_12_config_fail_closed_exit_2_and_json_error(tmp_path, raw_cfg, expected_substr):
    """#12: 非法 .drogonscan.json 在 scan 模式一律 exit 2,--format json 输出合法 JSON 错误。"""
    (tmp_path / ".drogonscan.json").write_text(raw_cfg, encoding="utf-8")
    (tmp_path / "a.cc").write_text("void f() {}\n", encoding="utf-8")

    r_human = _run_scan(tmp_path, "--format", "human", ".")
    assert r_human.returncode == 2
    assert expected_substr in r_human.stderr

    r_json = _run_scan(tmp_path, "--format", "json", ".")
    assert r_json.returncode == 2
    err_obj = json.loads(r_json.stdout)
    assert expected_substr in err_obj["error"]
    assert err_obj["total"] == 0


def test_p1_17_same_file_double_hit_first_ignored_second_reported(tmp_path):
    """#17: 同文件双命中,第 1 处带 ignore、第 2 处无标记 -> 第 2 处仍报且行号准确(防短路 FN)。"""
    (tmp_path / "client.cc").write_text(
        "void a() {\n"
        "  client->sendRequest(req, kTimeout); // drogon-scan-ignore: CPP.007\n"
        "}\n"
        "void b() {\n"
        "  client->sendRequest(req);\n"
        "}\n",
        encoding="utf-8",
    )

    r = _run_scan(tmp_path, "--format", "json", ".")
    assert r.returncode == 0, r.stderr
    data = json.loads(r.stdout)
    assert data["suppressed"] == 1
    assert data["total"] == 1
    rule = data["findings"][0]["rules"][0]
    assert rule["rule_id"] == "CPP.007"
    assert rule["line"] == 5


def test_p1_18_inline_ignore_with_trailing_reason(tmp_path):
    """#18: 行内标记带尾随理由说明仍正常生效。"""
    (tmp_path / "smoke.cc").write_text(
        "void f() {\n"
        "  client->sendRequest(req, kTimeout); // drogon-scan-ignore: CPP.007 -- smoke thread\n"
        "}\n",
        encoding="utf-8",
    )

    r = _run_scan(tmp_path, "--format", "json", ".")
    assert r.returncode == 0, r.stderr
    data = json.loads(r.stdout)
    assert data["total"] == 0
    assert data["suppressed"] == 1


def test_p1_19_multiline_rule_inline_ignore_on_key_line(tmp_path):
    """#19: 跨行规则(CFG.002)在 username 关键行带行内标记可正常抑制,无标记照报。"""
    (tmp_path / "ok.yaml").write_text(
        "db_clients:\n"
        "  - host: 127.0.0.1\n"
        "    username: app # drogon-scan-ignore: CFG.002 -- legacy fixture\n",
        encoding="utf-8",
    )
    (tmp_path / "bad.yaml").write_text(
        "db_clients:\n"
        "  - host: 127.0.0.1\n"
        "    username: app\n",
        encoding="utf-8",
    )

    r = _run_scan(tmp_path, "--format", "json", ".")
    assert r.returncode == 0, r.stderr
    data = json.loads(r.stdout)
    assert data["suppressed"] == 1
    files = {fnd["file"].replace("\\", "/") for fnd in data["findings"]}
    assert files == {"bad.yaml"}


def test_p1_20_rule_level_exclude_does_not_skip_other_rules(tmp_path):
    """#20: rules.CPP.007.exclude 仅跳过 CPP.007,同文件 CPP.001 与 TEST.001 仍必须报。"""
    (tmp_path / ".drogonscan.json").write_text(
        json.dumps({"rules": {"CPP.007": {"exclude": ["tests/**"]}}}),
        encoding="utf-8",
    )
    tdir = tmp_path / "tests"
    tdir.mkdir()
    (tdir / "a.cc").write_text(
        "void f() {\n"
        "  client->sendRequest(req, kTimeout);\n"
        "  FILTER_ADD(Bad);\n"
        "  done();\n"
        "}\n",
        encoding="utf-8",
    )

    r = _run_scan(tmp_path, "--format", "json", ".")
    assert r.returncode == 0, r.stderr
    data = json.loads(r.stdout)
    assert data["excluded_files"] == 0
    assert data["rule_exclusions"] == 1
    ids = {x["rule_id"] for x in data["findings"][0]["rules"]}
    assert "CPP.007" not in ids
    assert {"CPP.001", "TEST.001"}.issubset(ids)


def test_p1_22_hook_bad_config_fails_safe_and_multiedit_newline_isolation(tmp_path):
    """#22: hook 模式坏配置 fail-safe 照常告警;MultiEdit 换行拼接不跨片段误抑制。"""
    (tmp_path / ".drogonscan.json").write_text("{broken json", encoding="utf-8")
    f = tmp_path / "app.cc"
    f.write_text("void f() {}\n", encoding="utf-8")

    r = _run_hook(
        tmp_path,
        {
            "tool_name": "MultiEdit",
            "tool_input": {
                "file_path": str(f),
                "edits": [
                    {"new_string": "client->sendRequest(req); // drogon-scan-ignore: CPP.007"},
                    {"new_string": "client->sendRequest(req2);"},
                ],
            },
        },
    )
    assert r.returncode == 0, r.stderr
    msg = json.loads(r.stdout).get("systemMessage", "")
    assert "CPP.007" in msg


def test_p1_23_antigravity_hook_respects_gtest_gate_and_inline_ignore(tmp_path):
    """#23: scripts/antigravity-hook.py 同步支持 gtest 门与行内 ignore,真违规仍 deny。"""
    ag_hook = REPO_ROOT / "scripts" / "antigravity-hook.py"

    # 1. gtest 文件写 ASSERT_EQ -> allow
    tdir = tmp_path / "tests"
    tdir.mkdir()
    gt = tdir / "SampleTest.cc"
    gt.write_text("#include <gtest/gtest.h>\nTEST(A, B) {}\n", encoding="utf-8")
    p_gt = {
        "toolCall": {
            "name": "edit_file",
            "args": {"Path": str(gt), "Replacement": "ASSERT_EQ(1, 1);"},
        }
    }
    r1 = subprocess.run(
        [sys.executable, str(ag_hook)],
        cwd=str(tmp_path),
        input=json.dumps(p_gt),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert r1.returncode == 0, r1.stderr
    assert json.loads(r1.stdout)["decision"] == "allow"

    # 2. 带行内 ignore 的 CPP.007 -> allow
    p_ign = {
        "toolCall": {
            "name": "write_file",
            "args": {
                "Path": str(tmp_path / "smoke.cc"),
                "Content": "client->sendRequest(req, kTimeout); // drogon-scan-ignore: CPP.007\n",
            },
        }
    }
    r2 = subprocess.run(
        [sys.executable, str(ag_hook)],
        cwd=str(tmp_path),
        input=json.dumps(p_ign),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert r2.returncode == 0, r2.stderr
    assert json.loads(r2.stdout)["decision"] == "allow"

    # 3. 无豁免的真违规 -> deny
    p_bad = {
        "toolCall": {
            "name": "write_file",
            "args": {
                "Path": str(tmp_path / "handler.cc"),
                "Content": "client->sendRequest(req, kTimeout);\n",
            },
        }
    }
    r3 = subprocess.run(
        [sys.executable, str(ag_hook)],
        cwd=str(tmp_path),
        input=json.dumps(p_bad),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert r3.returncode == 0, r3.stderr
    out3 = json.loads(r3.stdout)
    assert out3["decision"] == "deny"
    assert "CPP.007" in out3["reason"]


def test_p1_cpp007_message_mentions_inline_ignore():
    """§3.5: CPP.007 消息包含非事件循环线程与行内标记指引。"""
    msg = _rule("CPP.007").message
    assert "drogon-scan-ignore: CPP.007" in msg


def test_cpp011_variants_severity_and_redos(tmp_path):
    """v1.9.14 CPP.011: 覆盖 final/多继承/drogon::/,false,放行 WebSocketCoroController,且防 ReDoS 与不阻断 Antigravity。"""
    import time

    rule = _rule("CPP.011")
    assert rule.severity == "warning"
    assert "WebSocketCoroController" in rule.message
    assert "drogon-scan-ignore: CPP.011" in rule.message

    positives = [
        "class W final : public Base, public drogon::WebSocketController<W, false> { void h() { co_await x(); } };",
        "class W : public WebSocketController<W>\n{\n  void handleNewMessage(...) {\n    co_await x();\n  }\n};",
    ]
    for code in positives:
        assert ptu.scan_text(code, [rule]), f"CPP.011 漏报: {code}"

    negatives = [
        "class W : public drogon::WebSocketCoroController<W> { Task<> handleNewMessageCoro(...) { co_await x(); } };",
        "class W : public WebSocketController<W> { void handleNewMessage(...) { conn->send(msg); } };",
    ]
    for code in negatives:
        assert not ptu.scan_text(code, [rule]), f"CPP.011 误报: {code}"

    # ReDoS guard (< 1s)
    evil = "class A : public WebSocketController<A> {" * 20000
    t0 = time.monotonic()
    assert not ptu.scan_text(evil, [rule])
    assert time.monotonic() - t0 < 1.0

    # Advisory severity -> Antigravity PreToolUse allows (never blocks valid async_run)
    ag_hook = REPO_ROOT / "scripts" / "antigravity-hook.py"
    payload = {
        "toolCall": {
            "name": "write_file",
            "args": {
                "Path": str(tmp_path / "ws.cc"),
                "Content": "class W : public WebSocketController<W> { void h() { co_await x(); } };\n",
            },
        }
    }
    r = subprocess.run(
        [sys.executable, str(ag_hook)],
        cwd=str(tmp_path),
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["decision"] == "allow"


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__]))
