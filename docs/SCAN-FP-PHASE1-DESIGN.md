# 扫描器误报治理 — 第一期(确定性机制)设计文档

- 日期:2026-12-21 · 状态:待用户审阅 · 基线:`drogon-skills@0.8.0`(master `3efb069`)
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

- 精确名新增:`worktrees`、`dist`、`out`、`target`、`vendor`、`third_party`、`3rdparty`、`venv`、`.venv`(既有 `__pycache__`/`.git`/`node_modules`/`build` 不动);前缀新增仅 `cmake-build-*`(IDE 强约定)。
- **点目录一律剪枝**(目录名以 `.` 开头)——覆盖 `.worktrees`、`.github`、`.idea` 等;`.worktrees` 因点目录规则自动命中。
- **精确名单纪律**:不用宽前缀。反例:`build*` 会误杀 `builder/` 这类潜在源码目录 → FN,违反设计原则;仅 `cmake-build-*` 因命名空间专属可前缀。逐类目依据:

| 类目 | 定义性排除依据 |
|---|---|
| `worktrees`/点目录 | 分支快照与宿主/CI 工具配置,不属于"项目当前活源码"——扫描器的契约对象 |
| `build`/`cmake-build-*`/`target`/`dist`/`out` | 构建产物 |
| `vendor`/`third_party`/`3rdparty`/`node_modules` | 第三方/依赖代码,纪律规则约束的是项目自有代码 |

- 逃生口(确定性):**显式文件参数永不被剪**;**显式目录参数的根自身不被剪**(剪枝只作用于下行 `dirnames`)。要扫点目录就显式传 `scan .github/...`。
- 不做:尊重 `.gitignore`(一期不做——gitignored 语义二义:可能是垃圾,也可能是有意私有的真实运行配置如 `config.local.json`,自动跳过 = 概率性漏报;二期 opt-in `--respect-gitignore`)。

### 3.2 TEST.002 gtest 门(P 类,唯一默认开启的门)

- `Rule` 增加末位字段 `gate: str = ""`(NamedTuple 默认值,向后兼容;tests/test_posttooluse.py 无位置构造,已核实)。门语法:`"!name"` = 门正则命中则跳过该规则;空串 = 无门。仅 TEST.002 配 `gate="!gtest-include"`。
- 门正则注册表:`gtest-include = r"#\s*include\s*[<\"][^<>\"]*(?:gtest|gmock)/"`。
- **确定性证明**:gtest/gmock 头在场 ⇒ `ASSERT_*` 必然解析为 gtest 的宏(gtest 定义它们;drogon_test.h 不定义任何 `ASSERT_*`)⇒ 该文件编译运行于 gtest ⇒ 规则前提("误写了 drogon 才需要的宏")被证伪。混合包含(gtest 与 drogon_test.h 同时在场的病态文件)同样放行:`ASSERT_*` 无论如何解析到 gtest,不存在"误用 drogon 宏"的编译事实。
- 求值文本:scan 模式 = 正在扫描的全文;hook 模式 = **磁盘全文 + 新增文本**(Write 的 content 即全文;Edit 读盘拼 new_string)。读盘失败 → 退化为仅新增文本求值,try/except 包裹,**never-blocks 契约保持**。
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

- 发现位置:仅 `<cwd>/.drogonscan.json`,不向上搜索。两个 wrapper(npm `scanner.mjs` / py `scanner.py`)均已汇入 `scan_paths` 且调用前 cwd = 项目根,天然覆盖,**wrapper 零改动**。钩子模式同样按 cwd 发现;host 未在项目根起钩子 → 找不到配置 → 不排除(退化为多告警,原则对齐)。
- glob 语义:`fnmatch`(标准库,`*` 跨分隔符),对以 `/` 分隔的 relpath 及其每一级祖先目录做匹配;目录命中即整棵排除。
- **fail-closed 校验**(与仓库"取不到上游 refs 判红"纪律一致):非法 JSON、未知顶层键、`rules` 内未知 rule_id、值类型不符 → **exit 2 并明确报错**,不静默忽略。
- 作用域:scan 与 hook 双模式生效;命中 exclude 的文件整文件跳过。

**行内标记**(语法无关的行级 token 机制):

```cpp
client->sendRequest(req, kTimeout);  // drogon-scan-ignore: CPP.007
// drogon-scan-ignore-next-line: CPP.007, CFG.003
```
```yaml
ssl: "true"   # drogon-scan-ignore: CFG.003
```

- 机制:命中行文本(或紧邻前一行,`-next-line` 形态)含 `drogon-scan-ignore(-next-line)?:` 且列出匹配 rule_id(逗号分隔) → 该条命中被抑制。
- **硬规则:必须带 rule_id,禁止裸标记与通配**;ID 不匹配 → 不抑制、告警照发(用户立刻看到未生效,天然可见)。
- 机制与注释语法解耦(只认行内 token),C++/YAML/CSP 通用;**JSON 文件无注释 → 行内标记不可用**,出口只有 config exclude(文档写明)。
- hook 模式:只对新增文本片段内可见的标记生效;`-next-line` 标记行在片段外时钩子仍会提醒(钩子为建议性 never-blocks,可接受,文档写明)。
- **抑制必须可见**:human 输出尾部固定追加 `suppressed by inline markers: N` 与 `files excluded by config: M (patterns: ...)`;JSON 顶层追加 `"suppressed": N`(纯增量字段)。

### 3.4 行号化输出(R 类)

- 新内部函数按 `(Rule, 首匹配行号)` 返回;`scan_text(text, rules)` 保持现签名与语义(去重规则列表)作为薄包装 —— 既有测试与 `violations_map_for` 调用方零破坏。
- human 行格式:`- [CFG.003] (error) line 67: msg`;JSON:`findings[].rules[].line`(1 起,纯增量超集,v0.4.0 加 `rules[]` 有先例)。
- ReDoS 纪律:第四轮 F1 已对规则正则上界化,`finditer` 与 `search` 同正则同代价,无新增回溯风险。

### 3.5 CPP.007 消息补强(R 类)

消息追加一句(英文,随 0.8.0 文案口径):

> Calling from your own non-event-loop thread (test clients, standalone smoke mains) is legitimate — if so, append `// drogon-scan-ignore: CPP.007` to the call line.

告警照发,零压制;只缩短分流时间。实现时核实 tests/test_posttooluse.py 是否存在依赖该消息全文的断言(已核实现有 62 行拼写表只测模式不测消息,:713 的消息断言属 CFG.001,不受影响)。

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
    · openapi 两文件 → config exclude("API 描述文档,非 drogon 配置")
    · values.yaml:67 → 行内 # drogon-scan-ignore: CFG.003(已实证是 Helm env 字符串值)
    · tests/** + libs/*/test 的 CPP.007 → config exclude(已核实测试客户端均在自有线程)
    · main.cc:220 → 行内 // drogon-scan-ignore: CPP.007(冒烟探活独立线程)
 ── 0,strict 全绿;每处"不报"有署名,33 条存量中 31 条仍以告警形式可回溯 ──
```

## 6. 不变式与错误处理

- **stdlib-only + Python ≥ 3.7**(npm 宿主下界,npm/lib/scanner.mjs:22 的门槛);不引任何第三方依赖(glob 匹配用标准库 `fnmatch`)。
- **单引擎**:一期代码改动仅 `hooks/posttooluse.py` + `tests/test_posttooluse.py`(+本设计文档);两个 wrapper 零改动(一期无新旗标)。
- **JSON 输出向后兼容超集**:`violations[]`/`total` 字段名与语义不变,新增 `line`/`suppressed`。
- **钩子 never-blocks**:读盘、读配置的任何失败一律静默降级,不抛 traceback。
- **fail-closed**:配置非法(解析失败/未知键/未知 rule_id)→ exit 2 拒绝扫描,不带着坏配置继续跑。
- **抑制可见**:凡"不报"必有署名(标记计数 / 排除计数),无静默通道。
- **fp→fn 方向守卫**:剪枝表禁宽前缀;门控仅限可证伪前提;一切"少报"的机制必须 opt-in。

## 7. 测试计划(tests/test_posttooluse.py,每机制正反成对)

夹具树(临时目录构造,复刻 fulla 场景):

| # | 场景 | 断言(正向 = 该报仍报,反向 = 不该报不报) |
|---|---|---|
| 1 | `.worktrees/w1/x.cc` 含违规 | 反向:零命中(剪枝);正向对照:同文件显式传参 `scan .worktrees/w1/x.cc` 仍报 |
| 2 | `.github/workflows/release.yml` 含 `"password":` | 反向:零命中(点目录);显式传文件参数仍报 |
| 3 | `config.json` 含 `db_clients` + `"password":` | 正向:CFG.001 仍报(真实配置不受任何一期门影响) |
| 4 | `openapi.yaml` 含 `"password":` | 正向:CFG.001 仍报(warning)——一期不设特征门,宁可误报 |
| 5 | `helm/values.yaml` 含 `ssl: "true"` | 正向:CFG.003 仍报 |
| 6 | `libs/g/test/GTest.cc` 含 gtest 头 + `ASSERT_EQ` | 反向:TEST.002 不报(gtest 门);CPP 系违规在该文件仍报(门只作用 TEST.002) |
| 7 | `tests/d/T.cc` 含 drogon_test 头 + `ASSERT_EQ`(无 gtest 头) | 正向:TEST.002 仍报(门控正对照,决策②钉死) |
| 8 | `tests/int/T.cc` 含同步 `sendRequest(req, kTimeout)` | 正向:CPP.007 仍 error(test 路径不降级,决策②守卫) |
| 9 | 违规行带 `// drogon-scan-ignore: CPP.007` | 反向:该条抑制;`suppressed` 计数 +1;同文件其他规则命中不受影响 |
| 10 | 前一行 `drogon-scan-ignore-next-line: CFG.003` + `ssl: "true"` 行 | 反向:抑制;标记 ID 写错(如 CPP.001)→ 不抑制照报 |
| 11 | config exclude 命中文件/目录 | 反向:文件不出现在 findings;尾部排除计数正确 |
| 12 | config 非法 JSON / 未知 rule_id / 未知顶层键 | 三者均 exit 2 且报错信息含具体原因(fail-closed) |
| 13 | human 输出含 `line N`;JSON `rules[].line` 为 1 起整数 | 正向 |
| 14 | hook 模式:磁盘含 gtest 头、payload 新增 `ASSERT_TRUE` | 反向:不告警(门对磁盘全文求值);磁盘不可读时退化为仅新增文本、不抛 |
| 15 | `--strict` + 任一 finding | 正向:exit 1(语义未放宽,决策①守卫);零 finding → 0 |
| 16 | 目录名 `builder/` 含违规源文件 | 正向:仍报(剪枝精确名单防 FN 守卫) |

既有套件回归:全部既有用例零改动通过(`scan_text` 签名兼容、`Rule` 末位默认字段)。

## 8. 验收标准

1. `pytest tests/` 全绿(不硬编码数字,以当轮实数为准)。
2. `gen-host-artifacts.py --check`、`check-consistency.py` 全绿(一期不改生成产物;若实现中发现钩子文案受一致性守卫管辖,按守卫同步纪律一并更新)。
3. 第 7 节夹具矩阵全绿;其中 #1 正向对照、#7、#8、#15、#16 是"宁可误报"原则的方向守卫,CI 永久钉死。
4. 语义守卫:一期交付后,TEST.002/CPP.007/CFG 系规则的正则与 severity **零改动**;新增机制全部位于规则匹配的外围(遍历/门/标记/输出)。
5. fulla 实测:按 §5 声明 ~5 处后 `scan --strict` 退出码 0;输出含 `suppressed by inline markers: 2`(helm + main.cc)与 `files excluded by config: 31`(openapi ×2 + tests/libs-test ×29)的署名回溯——33 条存量告警全部转为可见计数,无一条静默消失。

## 9. 二期预告(全部 opt-in,默认关闭,文档明码标价漏报代价)

`drogon-config` 特征门(CFG 系)→ `drogon-include` 门(仅 CPP.007)→ `--respect-gitignore` → baseline(批量声明)→ `--fail-on`/severity 覆盖。顺序即建议实施序;每项独立成批次,任一可单独放弃。

## 10. 落地流程

设计文档(本文)→ 用户审阅 → writing-plans 出实现计划(批次:①L0+gtest 门+行号化 ②声明面+fail-closed ③消息+夹具矩阵收口)→ 逐批 TDD 实现 → 门禁(`--check`、`check-consistency`、pytest)→ commit + push + PR(合并归用户)→ CHANGELOG `[Unreleased]` 登记(随实现 PR,不随本文档)→ `0.9.0`。
