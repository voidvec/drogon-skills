# Drogon v1.9.14 Baseline Upgrade Design (`drogon-skills` v0.9.0)

- **Date**: 2026-12-22 · **Target Release**: `drogon-skills@0.9.0` (base `0.8.1`)
- **Upstream Baseline**: `drogon` `refs/tags/v1.9.13` → `refs/tags/v1.9.14` (55 commits, 43 public header / CLI / config files changed; `trantor` submodule `63a4e5e1` → `78e480f5`).
- **Scope Discipline**:
  - Update all **living sources of truth** (`docs/RULES.source.md`, affected skills under `skills/`, `hooks/posttooluse.py`, `tests/test_skills_facts.py`, `tests/test_posttooluse.py`, `README.md`, `README.zh-CN.md`, `docs/SKILL-AUTHORING.md`) and regenerate all 12 host artifacts via `scripts/gen-host-artifacts.py`.
  - Keep **historical audit records** (`docs/BASELINE-V1.9.13-FACT-ERRORS.md`, `docs/PRIVATE-COORDS-INLINE.md`, past `CHANGELOG.md` entries) untouched.

## 1. Source-Verified v1.9.14 Additions & Skill Mapping

| Skill / File | Verified v1.9.14 Source Changes | Planned Update |
|---|---|---|
| `drogon-gen-websocket` | `lib/inc/drogon/WebSocketController.h:37-41, 150-269`: C++20 `WebSocketCoroController<T, AutoCreation>` & `WebSocketCoroControllerBase` (`handleNewMessageCoro`, `handleNewConnectionCoro`, `handleConnectionClosedCoro`) + macros `WS_CORO_PATH_LIST_BEGIN` / `WS_CORO_PATH_ADD` / `WS_CORO_ADD_PATH_VIA_REGEX` / `WS_CORO_PATH_LIST_END`; `PubSubService.h`: allows modifying subscriptions inside callbacks & randomized topic hashing | Add full coroutine WebSocket controller section & template; document PubSub callback-safe unsubscribe/subscribe |
| `drogon-gen-coroutine-handler` & `docs/RULES.source.md` | Same `WebSocketCoroController` addition + `Task` `promise_type` non-aggregate fix for Clang 21 (`#2580`) | Add cross-reference to `WebSocketCoroController` in routing table and coroutine skill; update baseline declaration `v1.9.13` → `v1.9.14` |
| `drogon-gen-db-config` | `lib/src/ConfigLoader.cc:573-605`, `orm_lib/inc/drogon/orm/DbClient.h:145, 367`, `DbConfig.h:38, 53, 62`, `HttpAppFramework.h:1408, 1416`:<br>• `db_clients[].reconnect_interval` (default `1.0`s) & `DbClient::setReconnectInterval(double)`<br>• SQLite `db_clients[].initialization_queries` (array of SQL strings run on every pool connection) & `DbClient::newSqlite3Client(connInfo, connNum, initializationQueries)`<br>• `app().hasDbClient(name)` / `app().hasFastDbClient(name)` (must be called after `app().run()`) | Document `reconnect_interval`, SQLite `initialization_queries` (e.g. `PRAGMA journal_mode=WAL;`, `PRAGMA foreign_keys=ON;`), and `hasDbClient`/`hasFastDbClient` |
| `drogon-gen-orm-model` | `drogon_ctl/create_model.cc:1073, 1189, 1296, 1485-1497`: **`--namespace <name>`** CLI flag and `model.json` `"namespace"` key (defaults to `dbname` for PG/MySQL, `"sqlite3"` for SQLite3); auto-relationship alias deduplication (`setTargetTableAlias`); global `drogon_ctl` `-se`/`--source-ext` and `-he`/`--header-ext` flags (`drogon_ctl/help.cc:29-35`) | Correct v1.9.13 note that `--namespace` did not exist; document `--namespace` + `model.json` `"namespace"`, `-se`/`-he` flags, and updated `create_model.cc:1517-1530` coordinates |
| `drogon-gen-http-client` | `lib/inc/drogon/HttpClient.h:192, 237`: `HttpClient::addHeader(std::string field, const std::string &value)` (default headers; per-request headers take precedence) and `HttpClient::outstandingRequests() const` (buffered + in-flight count); timeout now releases callback ownership immediately (`#2609`) | Document default client headers via `addHeader()`, backpressure inspection via `outstandingRequests()`, and timeout callback lifetime guarantee |
| `drogon-gen-orm-crud` | `Field.h`/`Result.h`: `SqlType` & `ColumnMeta` abstraction & MySQL result handling; PostgreSQL bounded prepared statement cache (`#2618`) & typed errors (`#2616`); `const std::string_view` SQL binding (`#2571`); `SqlBinder::operator>>` rejects unclassifiable callbacks (`#2606`); SQLite connection reuse after failed transaction commit (`#2597`) | Add v1.9.14 ORM notes (bounded PG statement cache, `const std::string_view` binding, typed PG errors) |
| `drogon-gen-cmake` | `CMakeLists.txt:12, 19-25, 200-211, 242-246`: `DROGON_USE_BOOST_UUID` option, `jsoncpp` CONFIG mode + `USE_STATIC_LIBS_ONLY` (`jsoncpp_static`), `DEFAULT_SOURCE_EXTENSION`/`DEFAULT_HEADER_EXTENSION` | Document `DROGON_USE_BOOST_UUID` and `USE_STATIC_LIBS_ONLY` jsoncpp static linking; update Conan example `drogon/1.9.13` → `drogon/1.9.14` |
| `drogon-gen-test` | `lib/src/drogon_test.cc:66, 151-175`: batch test selection via `-r <test1> <test2> ...` (validates all names before running, rejects duplicates); test runner returns normally instead of calling `exit()`; `DROGON_TEST_NOINLINE` compile-time speedup | Document batch `-r <tests...>` selection and return-vs-exit improvement |
| `drogon-setup-config` & `drogon-gen-plugin` | `ConfigLoader.cc:84` (`bytesSize` bug for numbers ending in `6` fixed); NUL static path & `CL+TE` request rejection; `RealIpResolver` IPv6 support (`#2598`) | Update `ConfigLoader.cc` line citations and note `RealIpResolver` IPv6 support |
| `drogon-gen-redis-config` & `drogon-create-controller` | Redis reconnect hostname re-resolution (`#2548`) & `POLLERR` spin fix (`#2608`); `drogon_ctl` `-se`/`-he` flags; invalid integer path params return `400` (`#2551`, PR `#2558`) | Update `create_controller.cc:26` citation, note `-se`/`-he`, and document `400` on invalid integer path params |

## 2. Source Coordinate Re-Anchoring (`v1.9.13` → `v1.9.14`)

All shifted `file:line` citations verified against `refs/tags/v1.9.14`:

| File | Concept | v1.9.13 Line | v1.9.14 Line | Consumers |
|---|---|---|---|---|
| `drogon_ctl/create_view.cc` | `[[ key ]]` (`OutPut1`) | `:155-164` | `:237-261` | `drogon-gen-csp-view`, `test_skills_facts.py` |
| `drogon_ctl/create_view.cc` | `{% expr %}` (`OutPut2`) | `:537-538` | `:262-265` | `drogon-gen-csp-view`, `test_skills_facts.py` |
| `drogon_ctl/create_model.cc` | `class_name` default `"/*"` & `className` | `:1443-1456` | `:1517-1530` | `drogon-gen-orm-model`, `test_skills_facts.py` |
| `drogon_ctl/create_controller.cc` | `create_controller::handleCommand` | `:28-59` | `:26-57` | `drogon-create-controller`, `test_skills_facts.py` |
| `lib/src/ConfigLoader.cc` | `log_size_limit` / `max_files` | `:164-165` | `:165-166` | `drogon-setup-config`, `test_skills_facts.py` |
| `lib/src/ConfigLoader.cc` | `client_max_websocket_message_size` | `:487-491` | `:489-497` | `drogon-gen-websocket`, `test_skills_facts.py` |
| `lib/src/ConfigLoader.cc` | `db_clients` `passwd`/`connection_number` | `:551-557` | `:553-558` | `drogon-gen-db-config`, `hooks/posttooluse.py`, `test_skills_facts.py` |
| `lib/src/ConfigLoader.cc` | `redis_clients` `username`/`passwd` | `:614-619` | `:634-635` | `hooks/posttooluse.py` |
| `lib/inc/drogon/HttpAppFramework.h` | `register*Advice` / `setClientMaxWebSocketMessageSize` | `:273-441, 920-928, 1301` | unchanged | `hooks/posttooluse.py`, `test_skills_facts.py` |
| `lib/inc/drogon/HttpClient.h` | sync `sendRequest` | `:133` | `:130` | `hooks/posttooluse.py` |

## 3. Hook Engine (`hooks/posttooluse.py`) & Fact Guards (`tests/test_skills_facts.py`)

### 3.1 New Rule `CPP.011` (Advisory, Symmetric to `CPP.006`)
- **ID / Severity / Guide**: `CPP.011` / `"warning"` / `"drogon-gen-websocket"`
  - **Why `warning` (not `error`)**: In Drogon v1.9.14, `WebSocketCoroController` itself bridges `void` callbacks via `drogon::async_run([]() mutable -> Task<> { co_await ...; })`. A callback-style `WebSocketController` using `drogon::async_run` is valid C++20, so `CPP.011` stays advisory (`warning`, never blocking Antigravity `PreToolUse` `deny`) and suggests migrating to `WebSocketCoroController<T>` or adding `// drogon-scan-ignore: CPP.011`.
- **Pattern** (bounded, ReDoS-safe, supports optional `final`, multiple inheritance, optional `drogon::`, `, false`, and never matches `WebSocketCoroController`; known advisory trade-off: `[^}]{0,600}?` misses `co_await` beyond 600 chars from class `{` or after a preceding method's `}`):
  ```python
  r"\bclass\s+[A-Za-z_]\w*(?:\s+final)?\s*:[^{;]{0,200}\b(?:drogon::)?WebSocketController\s*<[^<>;]{1,120}>[^{;]{0,60}\{[^}]{0,600}?\bco_await\b"
  ```
- **Message**: `"co_await inside a callback-style WebSocketController. In drogon >= 1.9.14, prefer deriving from WebSocketCoroController<T> and overriding handleNewMessageCoro / handleNewConnectionCoro / handleConnectionClosedCoro (WebSocketController.h:171). If you are intentionally bridging via drogon::async_run, append `// drogon-scan-ignore: CPP.011`."`
- **Existing Rules**: Keep all 22 existing rule regexes and severities unchanged; update `CPP.003` message to also mention `WS_CORO_PATH_ADD` and update `ConfigLoader.cc` / `HttpClient.h` line citations in messages/comments.
- **v1.9.14 Practitioner Caveats Incorporated** (from multi-angle review):
  - `WebSocketCoroController`: `AutoCreation=false` still dispatches via `DrClassMap::getSingleInstance<T>()`; no framework `try/catch` around `*Coro` overrides; per-event `async_run` tasks can interleave concurrently on the same connection.
  - `hasDbClient`/`hasFastDbClient`: only populated after `app().run()`; `is_fast: true` clients appear only in `hasFastDbClient()`.
  - SQLite `initialization_queries`: sequential `sqlite3_exec()` in `init()`, aborts connection on first error; ignored on non-sqlite3 clients; throws `std::runtime_error` on non-array/non-string.
  - `drogon_ctl create model --namespace`: space-separated `--namespace <ns>` only (not `--namespace=<ns>`).
  - Breaking pure virtuals / ABI: `hasDbClient`/`hasFastDbClient`, `outstandingRequests`/`addHeader`, `setReconnectInterval`, plus Trantor v1.5.29 `TcpConnection::localCertificate()` & `EventLoopThread::loop_` `weak_ptr` ABI break.

### 3.2 `tests/test_skills_facts.py` Updates
- All 33 `FORBIDDEN` tokens remain invalid in `v1.9.14` (keep count = 33).
- Re-anchor shifted `REQUIRED` line-number assertions to `v1.9.14` (`create_view.cc:237`, `create_view.cc:262`, `create_model.cc:1517`, `create_controller.cc:26`, `ConfigLoader.cc:489`, `ConfigLoader.cc:558`).
- Add v1.9.14 positive `REQUIRED` canaries: `WebSocketCoroController`, `WS_CORO_PATH_ADD`, `initialization_queries`, `reconnect_interval`, `hasDbClient`, `addHeader`, `DROGON_USE_BOOST_UUID`, `--namespace` (in `drogon-gen-orm-model`).

## 4. Batched Execution Plan

1. **Batch 1 (Done)**: Source evidence extraction & this design doc (`docs/UPGRADE-V1.9.14-DESIGN.md`).
2. **Batch 2**: Update `docs/RULES.source.md`, affected skills (`drogon-gen-websocket`, `drogon-gen-coroutine-handler`, `drogon-gen-db-config`, `drogon-gen-orm-model`, `drogon-gen-http-client`, `drogon-gen-orm-crud`, `drogon-gen-cmake`, `drogon-gen-test`, `drogon-setup-config`, `drogon-gen-plugin`, `drogon-gen-redis-config`, `drogon-create-controller`, `drogon-gen-csp-view`, `drogon-gen-monitoring`, `drogon-gen-rate-limiter`, `drogon-gen-session-auth`, `drogon-gen-stream`), `README.md`, `README.zh-CN.md`, `docs/SKILL-AUTHORING.md`.
3. **Batch 3 (TDD)**: Add `CPP.011` + ReDoS/positive/negative tests in `hooks/posttooluse.py` & `tests/test_posttooluse.py`; update `tests/test_skills_facts.py` coordinates & v1.9.14 canaries.
4. **Batch 4**: Bump `VERSION` → `0.9.0`, archive `CHANGELOG.md` `[0.9.0]`, update `.github/RELEASE_TEMPLATE.md`, run `gen-host-artifacts.py` + `sync-assets` + full gate suite (`gen-host --check`, `check-consistency`, `pytest tests/`).
