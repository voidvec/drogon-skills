# Drogon Backend Development Rules (Single Source of Truth)

> This file is the single host-neutral source of truth for the Drogon backend development rules (targeting drogon v1.9.14).
> Edit only this file, then run `python scripts/gen-host-artifacts.py` to regenerate `AGENTS.md`, `GEMINI.md`, `rules/AGENTS.md`, and `CLAUDE.md`.

## A. Async Callback Model (the highest discipline for every handler)

Every Drogon handler receives a `std::function<void(const HttpResponsePtr &)>` callback. **Whether a response is sent depends solely on whether the callback is invoked — it has nothing to do with whether the handler returns**.

1. **Exactly once**: every handler must invoke `callback` **exactly once on every code path** (including errors, exceptions, and early returns).
2. **Never twice**: invoking `callback` a second time is forbidden (undefined behavior; it may duplicate the response or pollute the connection).
3. **No synchronous blocking inside a handler**: never do blocking synchronous I/O in a handler (synchronous DB reads, `sleep`, long computations, blocking file I/O) and then call `callback`. Use drogon's async APIs, or offload the work to a thread pool and call `callback` right where the work completes.
4. **Capture the callback by value**: in async/deferred scenarios the `callback` must be **captured by value** into the closure so its lifetime outlives the handler stack frame; a dangling callback crashes.
5. **No exception may escape the handler**: wrap business logic in try/catch, and every catch path must call `callback(error response)`. The framework's default exception handler is only a safety net and **cannot replace** your callback guarantee. For a global net use `app().setExceptionHandler` (it still does not replace each handler's own discipline).
6. **Prefer coroutines**: when `__cpp_impl_coroutine` is defined and CMake sets `USE_COROUTINE=ON`, prefer coroutine handlers (`Task<HttpResponsePtr>`; the framework handles exception and response delivery). An `AsyncTask` that throws an unhandled exception calls `std::terminate`, so always try/catch it. **Bare coroutine handlers must take their req/callback parameters by value** (references dangle across suspend/resume). For coroutine details use the `drogon-gen-coroutine-handler` skill.

## B. Event Loop Model (Trantor IO)

Drogon runs on trantor event loops; the `number_of_threads` config decides the loop count (**a value of 0 means it is set automatically from the CPU hardware concurrency**), and every connection is pinned to one loop.

1. **Event-loop threads must not block**: never do any blocking work on an event-loop thread (synchronous DB calls, `sleep`, long computations, blocking file I/O) — it stalls every other connection on the same loop.
2. **Heavy/blocking work goes to a thread pool**: hand heavy work to a separate thread pool; when it completes, use `runInLoop` to dispatch back to the connection's own event loop and call `callback` there. Long-lived tasks can own a dedicated `trantor::EventLoopThread` (see the `drogon-gen-plugin` skill).
3. **Lock state shared across loops**: state shared across loops must be locked; better yet, keep it loop-local (`IOThreadStorage<T>`), or use `runInLoop` to dispatch access back to the owning loop. Touching a connection object (e.g. WebSocketConnection) from another thread requires dispatching back to its owning loop first.

## Skill Routing Table

For the tasks below, **proactively invoke the matching skill** — detailed templates, API signatures, and forbidden-pattern lists live in each skill's `references/code-guide.md`; they are loaded on demand to save context.

| Task | Skill | Notes |
|------|-------|-------|
| Create controllers (.h + .cc) | `drogon-create-controller` | simple/http/websocket; path-prefix differences, `{}`/`{N}` path parameters, WebSocket macros, auto-registration, lifecycle discipline |
| Modern lambda inline routes | `drogon-gen-lambda-handler` | `app().registerHandler` + `{N}` parameter binding; choose this or the classic macros, never mix them |
| ORM CRUD code | `drogon-gen-orm-crud` | callback + coroutine style; bans `execSqlSync`, dual callbacks, transaction discipline |
| Generate ORM models from a database | `drogon-gen-orm-model` | full `drogon_ctl create model` options; generated-code conventions, CMake integration, MSVC/C++20 codecvt shim, never hand-edit generated files |
| Database configuration | `drogon-gen-db-config` | PG/MySQL/SQLite; key-name blacklist, `loadConfigFile` exceptions, runtime `DrogonDbException`, SQL-injection protection |
| Redis config + usage | `drogon-gen-redis-config` | config + singleton/async/error/subscription-leak discipline; `execCommandAsync` dual callbacks, format args, coroutines |
| General config files | `drogon-setup-config` | listeners/app/SSL/static files/sessions; `custom_config`+`getCustomConfig`, `loadConfigJson`, multi-environment |
| CMake build | `drogon-gen-cmake` | find_package/ORM/coroutines; Conan 2, `drogon_create_views`, drogon_ctl model integration, MSVC specifics |
| Coroutine handler/middleware | `drogon-gen-coroutine-handler` | Task/AsyncTask semantics, by-value parameter lifetimes, `forwardCoro` (for coroutine WebSocket controllers use `drogon-gen-websocket`) |
| Outbound HTTP requests | `drogon-gen-http-client` | async/coroutine/reverse-proxy forward; sync `sendRequest` deadlock protection, timeout |
| CSP view templates | `drogon-gen-csp-view` | syntax cheat sheet, layouts, HttpViewData; `drogon_ctl create view` pipeline, never concatenate HTML |
| Filters (request interception) | `drogon-gen-filter` | auth/rate-limit/input validation; `doFilter(fcb,fccb)`, `AutoCreation=false` |
| Middleware (global processing chains) | `drogon-gen-middleware` | logging/CORS/performance timing; `invoke(nextCb,mcb)` |
| Plugins (system-level extensions) | `drogon-gen-plugin` | connection pools/third-party SDK init; lifecycle and `shutdown()` drain, dedicated EventLoopThread, static-lib registration loss |
| Advice (AOP aspects) | `drogon-gen-advice` | 11 built-in aspects; intercepting vs observing, registration timing |
| File upload | `drogon-gen-file-upload` | MultiPart parsing + validation + persistence; `setClientMaxBodySize`, path traversal |
| Streaming upload/download | `drogon-gen-stream` | RequestStream three-callback streaming upload; chunked streaming responses; large files without holding them in memory |
| Session login/auth | `drogon-gen-session-auth` | login/logout/auth; `changeSessionIdToClient` against fixation, cookie security (HttpOnly/Secure/SameSite) |
| WebSocket long-lived connections | `drogon-gen-websocket` | WS & coroutine WS controllers (`WebSocketCoroController`), macros, connection management/broadcast, cross-thread send safety, heartbeats |
| Rate limiting | `drogon-gen-rate-limiter` | Hodor plugin config + custom 429; programmatic `RateLimiter`/`SafeRateLimiter`; Redis distributed rate limiting |
| Monitoring metrics | `drogon-gen-monitoring` | PromExporter plugin + Counter/Gauge/Histogram collection; never hand-write /metrics |
| Testing | `drogon-gen-test` | DROGON_TEST; assert macros, async tests, CMake registration (`ParseAndAddDrogonTests` only reads a target's SOURCES), custom main and port isolation |

## Universal Discipline (Cross-Skill)

- **All I/O must be async**: DB, Redis, outbound HTTP, and file operations must never block synchronously on the event-loop thread (see B.1). Details in each skill.
- **Every async operation needs dual callbacks**: handle both the success and the failure callback; the failure callback must `callback(error response)` (see A.1).
- **No exception may escape**: wrap everything inside a handler that may throw in try/catch; catch paths call `callback` (see A.5).
- **Config loading must try/catch**: `app().loadConfigFile()` throws `std::runtime_error` on failure; never ignore it.
- **Strict key names**: DB uses `passwd`/`user`/`dbname`, Redis uses `passwd`/`db`, general config uses `enable_session`/`number_of_threads` — wrong variants are forbidden (see the db-config / redis-config / setup-config skills).
- **Prefer built-in capabilities**: rate limiting prefers Hodor, metrics prefer PromExporter, access logs prefer AccessLogger — configure them, do not reinvent them (see the rate-limiter / monitoring skills).
- **Never hand-edit generated code**: `drogon_ctl`-generated ORM models / restful controllers are regeneration artifacts; customize via inheritance or wrapping (see the orm-model skill).

## Guardrail Backstop

The plugin also ships a **PostToolUse hook** (`hooks/posttooluse.py`) that automatically scans C++/CSP/config files after every Edit/Write, detecting high-frequency API misuse (nonexistent macros, deprecated APIs, sync-blocking deadlocks, `operator[]` misuse, etc.) and warning about it. Even if a rule is momentarily missed, the hook backstops it.
