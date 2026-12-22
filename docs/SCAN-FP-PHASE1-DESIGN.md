# 扫描器误报治理 — 第一期(确定性机制)设计文档

- 日期:2026-12-21 · 状态:待用户审阅(已吸收全方面评审修订) · 基线:`drogon-skills@0.8.0`(master `3efb069`)
- 触发事件:在 fulla C++ 项目上运行 `npx drogon-skills scan --strict` 产生 **169 条告警,经逐条核实全部为误报**(附件:CFG.001×5、CFG.003×2、TEST.002×105、CPP.007×57;其中 `.worktrees/v171-bench-rc` 重复扫描段 76 条、主树段 93 条)。
- 设计原则(**用户拍板,凌驾于一切精度优化**):**宁可误检测到,也不能放过** —— 工具不得做任何概率性压制;消误报只允许两条路:可证伪的前提排除,或用户显式声明。
- 交付形态:一期 = 默认行为变更(零概率压制);二期 = opt-in 精度优化(明码标价漏报风险)。版本落 `0.9.0`。

## 1. 根因定位(全部落在单引擎 `hooks/posttooluse.py`,行号以 v0.8.0 为准)

| # | 结构性缺口 | 位置 | fulla 证据 |
|---|---|---|---|
| 1 | 遍历过采:剪枝表仅 `__pycache__/.git/node_modules/build` 四项,无 gitignore、不跳点目录 | `_iter_scannable` posttooluse.py:376 | `.worktrees/` 整棵重扫 = 76 条;fulla `.gitignore:10` 实际已忽略该目录但引擎不读 |
| 2 | 分类过宽:任意 `.json/.yaml/.yml` 一律按 Drogon 配置处理 | `file_category` posttooluse.py:229 | CFG.001 打到 `release.yml`/`openapi.*`,CFG.003 打到 Helm `values.yaml` |
| 3 | CFG 规则无 Drogon 特征门,只匹配键名形态 | CFG.001 :172 / CFG.003 :186 | 4 个误报文件中 `db_clients/redis_clients/listeners/enable_session/number_of_threads` 特征键实测全 0 |
| 4 | TEST.002 不区分测试框架 | :198 | 主树 59 个命中文件全部 `#include <gtest/...>`(libs 下 gtest 文件 75 个同域) |
| 5 | CPP.007 线程上下文不可知;测试客户端/冒烟线程同步调用合法 | :88 | 主树 30 条中 29 条在 test 路径,1 条在 `examples/full-stack-host/src/main.cc` |
| 6 | `--strict` 对 warning 也非零退出;引擎无 exclude/抑制/任何控制面 | :455 | 任何一条 finding 都阻塞 CI |

模式错配(总根因):规则语义按钩子场景调校("模型刚写完 Drogon 代码、扫本次新增文本",上下文自带项目相关性),`--scan` 把同一套零门控规则放大到任意代码库全树。

## 2. 机制准入:四分类

| 类别 | 定义 | 一期处置 |
|---|---|---|
| **P 可证伪消除** | 能对单文件逻辑证明规则前提必然不成立 | ✅ 默认开启 |
| **R 零风险增强** | 告警照发、可见性不降,只改呈现 | ✅ 随一期交付 |
| **B 声明式豁免** | 用户显式声明"此处不是问题",漏报责任在声明人 | ✅ 可用,必须带可见计数 |
| **G 概率性门控** | 工具凭启发式猜"大概不适用" | ❌ 一期禁用;二期仅 opt-in |

## 3. 一期机制规格

### 3.1 L0 静态剪枝表扩充(P 类,`_iter_scannable`)

- **全树精确名剪枝**:既有 `__pycache__`、`.git`、`node_modules`、`build` 不动;新增高辨识度目录 `worktrees`、`vendor`、`third_party`、`3rdparty`、`venv`;前缀新增仅 `cmake-build-*`(IDE 强约定)。
- **仅扫描根目录一级(depth 0)剪枝**:`dist`、`out`、`target`。这些名称通用度较高(C++ 源码树深层可能存在 `src/target/x86.cc`、`src/out/writer.cc`),仅在扫描根目录第一层排除构建产物,不作用于深层子目录,避免静默 FN。
- **点目录一律剪枝**(目录名以 `.` 开头,覆盖 `.worktrees`、`.github`、`.idea`、`.venv` 等,无需在精确名表重复列点目录)。
- **精确名单纪律**:不用宽前缀。反例:`build*` 会误杀 `builder/` 这类潜在源码目录 → FN,违反设计原则;仅 `cmake-build-*` 因命名空间专属可前缀。逐类目依据:

| 类目 | 作用范围 | 定义性排除依据 |
|---|---|---|
| `worktrees`/点目录 | 全树 | 分支快照与宿主/CI 工具配置,不属于"项目当前活源码"——扫描器的契约对象 |
| `build`/`cmake-build-*` | 全树 | 构建产物(既有基线 + IDE 专属命名空间) |
| `dist`/`out`/`target` | 仅扫描根一级 | 顶层构建产物目录;限制深度以防误剪深层同名源码目录 |
| `vendor`/`third_party`/`3rdparty`/`node_modules`/`venv` | 全树 | 第三方/依赖代码与虚拟环境,纪律规则约束的是项目自有代码 |

- 逃生口(确定性):**显式文件参数永不被剪**;**显式目录参数的根自身不被剪**(剪枝只作用于下行 `dirnames`)。要扫点目录就显式传 `scan .github/...`;若当前工作目录本身位于点目录(如 `.worktrees/pr-123`)内执行 `scan .`,因不剪 root 自身同样可正常扫描。
- 不做:尊重 `.gitignore`(一期不做——gitignored 语义二义:可能是垃圾,也可能是有意私有的真实运行配置如 `config.local.json`,自动跳过 = 概率性漏报;二期 opt-in `--respect-gitignore`)。

### 3.2 TEST.002 gtest 门(P 类,唯一默认开启的门)

- `Rule` 增加末位字段 `gate: str = ""`(NamedTuple 默认值,向后兼容;tests/test_posttooluse.py 无位置构造,已核实)。门语法:`"!name"` = 门正则命中则跳过该规则;空串 = 无门。仅 TEST.002 配 `gate="!gtest-include"`。
- 门正则注册表:`gtest-include = r"(?m)^\s*#\s*include\s*[<\"][^<>\"]*(?:gtest|gmock)/"`。
  - **行首锚定防 FN**:必须带 `(?m)^\s*`,防止行内注释(如 `// migrated from #include <gtest/gtest.h>`)或字符串字面量误触发门控导致漏报。
  - **刻意要求目录斜杠**:不匹配无斜杠单头文件写法(`#include <gtest.h>`),宁可误报也不放宽门控。
- **确定性证明**:行首 `#include <gtest/...>` 或 `gmock/...` 在场 ⇒ `ASSERT_*` 必然解析为 gtest 的宏(gtest 定义它们;drogon_test.h 不定义任何 `ASSERT_*`)⇒ 该文件编译运行于 gtest ⇒ 规则前提("误写了 drogon 才需要的宏")被证伪。混合包含(gtest 与 drogon_test.h 同时在场的病态文件)同样放行:`ASSERT_*` 无论如何解析到 gtest,不存在"误用 drogon 宏"的编译事实。
- 求值文本:scan 模式 = 正在扫描的全文;hook 模式 = **磁盘全文 + 新增文本**(Write 的 content 即全文;Edit/MultiEdit/apply_patch 以 `cwd` 为基准解析相对路径并读盘拼 `new_text`,读取采用 `encoding="utf-8", errors="ignore"` 且设单文件读取上限 1 MiB 防大文件拖慢 hook)。读盘失败 → 退化为仅新增文本求值,try/except 包裹,**never-blocks 契约保持**。
- 门控只作用于 TEST.002:TEST.001(`done()`)与 TEST.003(`createDbClient`)不设门——gtest 文件里裸 `done()`/`createDbClient` 仍报,宁可误报。

### 3.3 声明面(B 类):`.drogonscan.json` + 行内标记

**配置文件**(一期仅 exclude,不做 severity 覆盖):

```json
{
  "exclude": ["deploy/helm/**", "apps/server/openapi.yaml"],
  "rules": {
    "CPP.007": { "exclude": ["tests/**", "libs/*/test/**"] }
  }
}
```

- 发现位置:仅 `<cwd>/.drogonscan.json`,不向上搜索;读取前通过 `_escapes_workspace` 校验配置文件自身不得通过符号链接逃逸工作区。两个 CLI wrapper(npm `scanner.mjs` / py `scanner.py`)均已汇入 `scan_paths` 且调用前 cwd = 项目根,天然覆盖,**wrapper 零改动**。钩子模式同样按 cwd 发现;host 未在项目根起钩子 → 找不到配置 → 不排除(退化为多告警,原则对齐)。
- **两级排除语义严格隔离**:
  - 顶层 `exclude`:命中后**整文件跳过**(目录命中则整棵剪枝),计入 `excluded_files`(文件数)。
  - `rules.<ID>.exclude`:**仅跳过该文件对该 `rule_id` 的检查**,同文件其他规则照常扫描(绝不整文件跳过,防 FN);每次命中并跳过一条 `(file, rule_id)` 计入 `rule_exclusions`。
- glob 语义:使用标准库 `fnmatch.fnmatchcase`(跨平台统一大小写敏感,避免 Windows 下 `fnmatch.fnmatch` 大小写不敏感造成与 Linux CI 行为漂移);待匹配路径统一归一化为 POSIX `relpath`(`\` 转 `/`,去除前导 `./`)。说明:`fnmatchcase` 中 `*` 跨 `/`;对以 `/**` 结尾的模式做前缀规范化(同时匹配去掉 `/**` 的目录本身及该目录下任意路径),确保顶层 `exclude` 的 `"dir/**"` 能在目录级生效。
- **schema 校验与双模式错误处理**(scan fail-closed / hook fail-safe):
  - 非法项:非法 JSON、根对象非 dict、未知顶层键(仅允许 `exclude`/`rules`)、`rules` 内未知 `rule_id`、**`rules.<ID>` 内未知子键**(一期仅允许 `exclude`)、值类型不符(`exclude` 必须为非空字符串数组)、或配置文件符号链接越界。
  - **scan 模式(fail-closed)**:一律 **exit 2 并明确报错**,不带着坏配置继续跑;`--format json` 时必须走 `_emit_scan_error(fmt, msg)` 输出合法 JSON 错误对象(`{"error": ..., "findings": [], "total": 0}`)。
  - **hook 模式(fail-safe / never-blocks)**:配置文件读取或校验失败时**忽略坏配置、照常执行全量扫描**(退化为多告警,绝不静默放过违规,也不抛 traceback)。

**行内标记**(语法无关的行级 token 机制):

```cpp
client->sendRequest(req, kTimeout);  // drogon-scan-ignore: CPP.007 -- smoke test thread
// drogon-scan-ignore-next-line: CPP.007, CFG.003 (intentional sync client)
```
```yaml
ssl: "true"   # drogon-scan-ignore: CFG.003 -- Helm env string
```

- **解析语法**:关键字大小写敏感,匹配 `drogon-scan-ignore:` 或 `drogon-scan-ignore-next-line:`,其后提取逗号分隔的合法 `rule_id` 列表(`[A-Z]+\.\d+`),允许在 ID 列表后附带尾随理由说明(遇到非逗号/非 ID token 如 `--`、`(` 或自由文字即停止解析 ID 列表,避免理由文字破坏匹配)。`-next-line` 严格仅作用于紧邻下一行(`line_no + 1`),不跳过空行或注释行。
- **硬规则:必须带显式 rule_id,禁止裸标记与通配**;ID 不匹配 → 不抑制、告警照发(用户立刻看到未生效,天然可见)。
- **逐匹配过滤(防首匹配短路 FN)**:内部扫描必须使用 `re.finditer` 遍历每条规则的全部匹配,逐条判定是否被行内标记覆盖——**仅跳过被覆盖的匹配,后续未覆盖的真违规必须照常报告**。针对跨行规则(`CPP.005`/`CPP.006`/`CPP.009`/`CSP.001`/`CFG.002`),检查该匹配覆盖的起止行(`start_line`..`end_line`)上的行内标记,以及 `start_line - 1` / `end_line - 1` 上的 `-next-line` 标记(例如 `CFG.002` 把标记写在 `username:` 行即可生效)。
- **机制边界**:与注释语法解耦(只认行内 token),C++/YAML/CSP 通用(字符串字面量中出现相同 token 亦会触发,属无 AST 下的已知取舍);**JSON 文件无注释 → 行内标记不可用**,出口只有 config exclude(文档写明)。
- **hook 模式与 `MultiEdit` 修复**:hook 模式只对新增文本片段内可见的标记生效(`-next-line` 标记行在片段外时钩子仍会提醒,钩子为建议性 never-blocks,可接受)。同步修复 `extract_new_text`(`hooks/posttooluse.py:313`)对 `MultiEdit` 的拼接逻辑:由空格 `' '.join` 改为 `'\n'.join`,避免前一个 edit 末尾的行内标记与下一个 edit 粘在同一行造成跨片段误抑制(FN)。
- **抑制必须可见(human 与 JSON 对等)**:
  - human 输出尾部固定追加 `suppressed by inline markers: N` 与 `excluded by config: M file(s), K rule-file skip(s)`(列出命中的 config patterns)。
  - JSON 顶层纯增量追加 `"suppressed": N`(按被行内标记抑制的匹配次数计)、`"excluded_files": M`(顶层 `exclude` 跳过的文件数)、`"rule_exclusions": K`(`rules.<ID>.exclude` 跳过的 `(file, rule_id)` 次数)。

### 3.4 行号化输出(R 类)

- 新内部函数基于 `re.finditer` 完成门控与行内标记过滤后,仍按既有契约**每文件每规则去重报 1 条**,返回 `(Rule, 首个未抑制命中的 1-based 行号)` 列表及被抑制匹配数;既有 `violations[]` 与 `rules[]` 保持 1:1 且不改变 `total` 的去重语义。`scan_text(text, rules)` 保持现签名与语义(去重规则列表)作为薄包装 —— 既有测试与 `violations_map_for` 调用方零破坏。
- human 行格式:`- [CFG.003] (error) line 67: msg`;JSON:`findings[].rules[].line`(1 起整数,纯增量超集,v0.4.0 加 `rules[]` 有先例)。
- ReDoS 纪律:第四轮 F1 已对规则正则上界化,`finditer` 与 `search` 同正则同代价,无新增回溯风险。

### 3.5 CPP.007 消息补强(R 类)

消息追加一句(英文,随 0.8.0 文案口径):

> Calling from your own non-event-loop thread (test clients, standalone smoke mains) is legitimate — if so, append `// drogon-scan-ignore: CPP.007` to the call line.

告警照发,零压制;只缩短分流时间。实现时核实 `tests/test_posttooluse.py` 与 `scripts/check-consistency.py` 是否存在依赖该消息全文的断言(已核实现有 62 行拼写表只测模式不测消息,:713 的消息断言属 CFG.001;`check-consistency.py:431` 仅检 `message`/`guide` 非空,不受影响)。

## 4. 一期明确不做(与二期去向)

| 机制 | 一期否决理由(原则对撞点) | 去向 |
|---|---|---|
| 尊重 `.gitignore` | gitignored ≠ 无关:可能是有意私有的真实运行配置,自动跳过 = 概率性漏报 | 二期 opt-in `--respect-gitignore` |
| CFG 系 drogon-config 特征门 | 特征键缺失 ≠ 非配置(仅 `custom_config` 的碎片配置会漏) | 二期 opt-in |
| `drogon-include` 门(CPP/TEST 系) | 伞头文件转发 drogon 头 → 漏报 | 二期 opt-in(仅 CPP.007) |
| CPP.007 test 类别降 severity | 测试文件内也可能有 handler 同步外呼的真违规;按目录降级 = 工具猜 | **永久放弃自动降级**,声明式替代 |
| `--strict` 语义变更(仅 error 红) | warning 不阻塞 = advisory 制度性不作为,违反原则;现状(任一 finding 阻塞)即原则的正确实现 | 不改;二期 opt-in `--fail-on` |
| baseline 文件 | 批量声明机器,规模化掩盖存量 | 二期 opt-in |
| config severity 覆盖 | "降级"思路的配置化 | 二期 opt-in |

## 5. fulla 消解账(169 → 0,`--strict` 语义未动)

```
169
 ├─ L0 静态剪枝        −77   (.worktrees 段 76 + 主树 .github/release.yml 1)
 ├─ gtest 门           −59   (主树 TEST.002)
 ── 剩 33 条,工具不再自动消任何一条 ──
    CFG.001 ×2  (openapi.yaml/json, warning)
    CFG.003 ×1  (deploy/helm/fulla/values.yaml:67, error)
    CPP.007 ×30 (29 测试路径 + 1 examples/full-stack-host/src/main.cc:220, error)
 ├─ 用户声明 ≈5 处     −33
    · openapi 两文件 → 顶层 config exclude("API 描述文档,非 drogon 配置") → excluded_files: 2
    · values.yaml:67 → 行内 # drogon-scan-ignore: CFG.003 -- Helm env string → suppressed +1
    · tests/** + libs/*/test/** 的 CPP.007 → rules.CPP.007.exclude(仅跳过 CPP.007,其余规则照常扫描) → rule_exclusions: K(覆盖该批测试文件,含 29 处原命中)
    · main.cc:220 → 行内 // drogon-scan-ignore: CPP.007 -- smoke probe thread → suppressed +1
 ── 0,strict 全绿;每处"不报"有署名,无一条静默消失 ──
```

## 6. 不变式与错误处理

- **stdlib-only + Python ≥ 3.7**(npm 宿主下界,`npm/lib/scanner.mjs:22` 的门槛);不引任何第三方依赖(glob 匹配用标准库 `fnmatch.fnmatchcase`)。
- **单引擎与消费方同步**:一期核心实现位于 `hooks/posttooluse.py` + `tests/test_posttooluse.py`(+本设计文档);两个 CLI wrapper(`npm/lib/scanner.mjs`、`src/drogon_plugin/scanner.py`)零改动(一期无新旗标)。**同步适配 `scripts/antigravity-hook.py`**(Antigravity 原生阻断型 PreToolUse 钩子),使其改调引擎新扫描入口(传 `file_path`、共享 gtest 门 / 行内标记 / `.drogonscan.json` 能力),避免用户加了合法行内豁免或编辑 gtest 文件时仍被 PreToolUse `deny` 阻断。
- **JSON 输出向后兼容超集**:`findings[].violations[]`/`total` 字段名与去重语义不变,新增 `findings[].rules[].line` 与顶层 `suppressed`/`excluded_files`/`rule_exclusions`。
- **双模式容错契约**:
  - **scan 模式 fail-closed**:配置非法(解析失败/未知键/未知 `rule_id`/未知规则子键/值类型非法/符号链接越界)→ exit 2 拒绝扫描(`--format json` 输出合法 JSON 错误对象)。
  - **hook 模式 fail-safe(never-blocks)**:读盘或读配置的任何失败一律静默降级为“忽略坏配置/仅新增文本、照常扫描告警”,不抛 traceback,也不放过告警。
- **抑制可见**:凡"不报"必有署名(行内标记计数 / 顶层文件排除计数 / 规则级跳过计数),human 与 JSON 同步输出,无静默通道。
- **fp→fn 方向守卫**:剪枝表禁宽前缀且通用目录(`dist`/`out`/`target`)限根一级;门控仅限行首锚定的可证伪前提;逐匹配过滤防首匹配短路;一切"少报"的概率机制必须 opt-in。

## 7. 测试计划(`tests/test_posttooluse.py`,每机制正反成对)

夹具树(临时目录构造,复刻 fulla 场景):

| # | 场景 | 断言(正向 = 该报仍报,反向 = 不该报不报) |
|---|---|---|
| 1 | `.worktrees/w1/x.cc` 含违规 | 反向:零命中(剪枝);正向对照:同文件显式传参 `scan .worktrees/w1/x.cc` 仍报;在 `.worktrees/w1` 内 `scan .` 仍报 |
| 2 | `.github/workflows/release.yml` 含 `"password":` | 反向:零命中(点目录);显式传文件参数仍报 |
| 3 | `config.json` 含 `db_clients` + `"password":` | 正向:CFG.001 仍报(真实配置不受任何一期门影响) |
| 4 | `openapi.yaml` 含 `"password":` | 正向:CFG.001 仍报(warning)——一期不设特征门,宁可误报 |
| 5 | `helm/values.yaml` 含 `ssl: "true"` | 正向:CFG.003 仍报 |
| 6 | `libs/g/test/GTest.cc` 含 gtest 头 + `ASSERT_EQ` | 反向:TEST.002 不报(gtest 门);CPP 系违规在该文件仍报(门只作用 TEST.002) |
| 7 | `tests/d/T.cc` 含 drogon_test 头 + `ASSERT_EQ`(无 gtest 头) | 正向:TEST.002 仍报(门控正对照,决策②钉死) |
| 8 | `tests/int/T.cc` 含同步 `sendRequest(req, kTimeout)` | 正向:CPP.007 仍 error(test 路径不降级,决策②守卫) |
| 9 | 违规行带 `// drogon-scan-ignore: CPP.007` | 反向:该条抑制;`suppressed` 计数 +1;同文件其他规则命中不受影响 |
| 10 | 前一行 `drogon-scan-ignore-next-line: CFG.003` + `ssl: "true"` 行 | 反向:抑制;中间插空行不生效;标记 ID 写错(如 CPP.001)→ 不抑制照报 |
| 11 | 顶层 config `exclude` 命中文件/目录(含 `dir/**`) | 反向:文件不出现在 findings;`excluded_files` 计数准确(JSON 与 human 一致) |
| 12 | config 非法 JSON / 未知顶层键 / 未知 `rule_id` / `rules.<ID>` 未知子键 / 越界符号链接 | 均 exit 2 且报错含具体原因;`--format json` 时 stdout 为合法 JSON 含 `error` 字段 |
| 13 | human 输出含 `line N`;JSON `rules[].line` 为 1 起整数 | 正向 |
| 14 | hook 模式:磁盘含 gtest 头、payload 新增 `ASSERT_TRUE` | 反向:不告警(门对磁盘全文求值);磁盘不可读时退化为仅新增文本、不抛 |
| 15 | `--strict` + 任一 finding | 正向:exit 1(语义未放宽,决策①守卫);零 finding → 0 |
| 16 | `builder/` 与深层 `src/target/`、`src/out/` 含违规源文件 | 正向:均仍报(精确名单 + 通用目录仅限根一级剪枝,防 FN 守卫) |
| 17 | 同文件双命中:第 1 处带 `// drogon-scan-ignore: CPP.007`,第 2 处无标记 | 正向:第 2 处仍报且 `line` 指向第 2 处,`suppressed == 1`(防首匹配短路 FN) |
| 18 | 行内标记带尾随理由:`// drogon-scan-ignore: CPP.007 -- smoke thread` | 反向:正常抑制,理由说明不干扰 ID 解析 |
| 19 | 跨行规则(`CFG.002` / `CPP.009`)在匹配关键行(如 `username:` 行)带行内标记 | 反向:正常抑制;无标记照报 |
| 20 | `rules.CPP.007.exclude` 命中 `tests/a.cc`,同文件含 `CPP.007` + `CPP.001` + `TEST.001` | 反向:`CPP.007` 跳过且 `rule_exclusions` +1;正向:`CPP.001` 与 `TEST.001` 仍报(防规则级 exclude 误跳整文件) |
| 21 | 注释或字符串中出现 `// #include <gtest/gtest.h>` + `ASSERT_EQ` | 正向:TEST.002 仍报(gtest 门行首锚点防 FN) |
| 22 | hook 模式遇非法 `.drogonscan.json` / `MultiEdit` 前段末尾带 ignore、后段无标记 | 正向:坏配置不崩且照常告警;`MultiEdit` 换行拼接不跨片段误抑制 |
| 23 | `scripts/antigravity-hook.py` 遇 gtest 文件 `ASSERT_EQ` 或带行内 ignore 的 `CPP.007` | 反向:返回 `allow`(不误 `deny`);无豁免的真违规仍 `deny` |

既有套件回归:全部既有用例零改动通过(`scan_text` 签名兼容、`Rule` 末位默认字段)。

## 8. 验收标准

1. `pytest tests/` 全绿(不硬编码数字,以当轮实数为准)。
2. `gen-host-artifacts.py --check`、`check-consistency.py` 全绿(一期不改生成产物;若实现中发现钩子文案受一致性守卫管辖,按守卫同步纪律一并更新)。
3. 第 7 节夹具矩阵(#1–#23)全绿;其中 #1 正向对照、#7、#8、#15、#16、#17、#20、#21、#22 是"宁可误报"原则的方向守卫,CI 永久钉死。
4. 语义守卫:一期交付后,TEST.002/CPP.007/CFG 系规则的正则与 severity **零改动**;新增机制全部位于规则匹配的外围(遍历/门/标记/输出/MultiEdit 换行拼接)。
5. fulla 实测:按 §5 声明 ~5 处后 `scan --strict` 退出码 0;输出明确呈现 `suppressed by inline markers: 2`(helm + main.cc)、`excluded_files: 2`(openapi ×2)及 `rule_exclusions > 0`(tests/libs-test 的 CPP.007 规则跳过)——全部豁免均转为可见署名计数(human 与 JSON 一致),无一条静默消失。

## 9. 二期预告(全部 opt-in,默认关闭,文档明码标价漏报代价)

`drogon-config` 特征门(CFG 系)→ `drogon-include` 门(仅 CPP.007)→ `--respect-gitignore` → baseline(批量声明)→ `--fail-on`/severity 覆盖。顺序即建议实施序;每项独立成批次,任一可单独放弃。

## 10. 落地流程

设计文档(本文)→ 用户审阅 → writing-plans 出实现计划(批次:①L0+gtest 门+行号化与逐匹配过滤 ②声明面+双模式容错+MultiEdit 换行修复 ③消息+`antigravity-hook.py` 同步+夹具矩阵 #1–#23 收口)→ 逐批 TDD 实现 → 门禁(`--check`、`check-consistency`、pytest)→ commit + push + PR(合并归用户)→ CHANGELOG `[Unreleased]` 登记(随实现 PR,不随本文档)→ `0.9.0`。
