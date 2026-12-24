# drogon-gen-plugin Implementation

## Input parsing

Extract from user input:
- `plugin_name`: Plugin class name (required)
- `purpose`: description of the purpose (required)
- `config_keys`: list of configuration keys (format `key1:type1,key2:type2`, read from `plugins[].config` in `config.json`)

## Plugin conventions

A Plugin is drogon's **system-level extension** mechanism, hosted by the framework, a single instance for the whole application lifecycle:

```cpp
class ${plugin_name} : public drogon::Plugin<${plugin_name}> {
  public:
    void initAndStart(const Json::Value &config) override {
        // third-party library initialization, connection pool creation, etc.
        // config comes from plugins[].config in config.json
    }
    void shutdown() override {
        // resource cleanup, closing connections
    }
};
```

### Key disciplines

- **Framework-hosted single instance**: each type is managed by `DrClassMap` + `PluginsManager`, a single instance per application.
- **Config declaration**: declare it in the `plugins` array of `config.json`:
  ```json
  {
    "plugins": [
      {
        "name": "${plugin_name}",
        "config": { /* the Json::Value passed to initAndStart */ }
      }
    ]
  }
  ```
- **Initialization timing**: `initAndStart()` is not called before `app().run()`; it is called **synchronously inside `app().run()`**, before the event loops have started (`HttpAppFrameworkImpl::run()`: `pluginsManagerPtr_->initializeAllPlugins(...)` at `HttpAppFrameworkImpl.cc:663`, which internally goes through `PluginsManager.cc:85` → `PluginBase::initialize()` (`plugins/Plugin.h:40-63`, line 49 calls `initAndStart(config_)` synchronously); `ioLoopThreadPool_->start()` is at `:688`, `getLoop()->loop()` at `:689`). Two consequences: (1) inside `initAndStart`, `getLoop()->queueInLoop(...)` / `runAfter(...)` only enqueue and execute once `loop()` is running; (2) before `app().run()` the plugin does not exist at all — **never** manually initialize a plugin in `main()` before `run()`. Also **never** do blocking work inside `initAndStart` (it stalls framework startup); put slow initialization on `std::async` or a separate thread.
- **Obtaining the instance**: business code uses `app().getPlugin<${plugin_name}>()` to get the singleton. **Never** manually `new` a Plugin.
- Evidence: `plugins/Plugin.h:67-71`

### Full lifecycle (verified against v1.9.14 source)

Timing chain (`HttpAppFrameworkImpl.cc:608-693` `run()` + `PluginsManager.cc`):

1. **Construction**: inside `run()`, `initializeAllPlugins` (`HttpAppFrameworkImpl.cc:663-675`) first calls `createPlugin(name)` for each entry of the config array — reflective construction via `DrClassMap::newSharedObject` (`PluginsManager.cc:90-100`) — and only proceeds once all are constructed.
2. **Dependency resolution**: after `setConfig(config)`, each plugin processes its `dependencies` array; `addDependency` creates the dependency edges (`PluginsManager.cc:56-75`). **A dependency not declared in the config triggers `LOG_FATAL` + `abort`** (`PluginsManager.cc:70-72`).
3. **initialize (depth-first)**: `plugin->initialize()` is called in declaration order (`PluginsManager.cc:82-87`); `initialize()` recursively initializes dependencies first, then calls `initAndStart(config_)`; a circular dependency goes straight to `LOG_FATAL` + `abort` (`Plugin.h:40-63`).
4. **Resources available at the run stage**: when `initAndStart` executes, the DB/Redis clients already exist — `createDbClients`/`createRedisClients` in `run()` (`HttpAppFrameworkImpl.cc:631-632`) run **before** `initializeAllPlugins` (`:663`); therefore `app().getDbClient()` is usable inside `initAndStart` (pay-plugin field experience). But ordinary business code must **not** fetch clients before `run()`.
5. **BeginningAdvice stage**: after all plugins are initialized, routing init runs, then `getLoop()->queueInLoop` executes all BeginningAdvices in sequence, and finally `startListening()` (`HttpAppFrameworkImpl.cc:676-686`) — see "Initialization ordering" below.
6. **shutdown()**: on application exit, `app().quit()` destroys the components inside the main loop in **reverse** initialization order (`HttpAppFrameworkImpl.cc:1053-1075`): `stopListening` → routing reset → **`pluginsManagerPtr_.reset()` (triggers `~PluginsManager`, which calls `shutdown()` on each plugin in reverse initialization order, `PluginsManager.cc:20-29`)** → Redis/DB manager reset → loop quit. Two corollaries:
   - inside `shutdown()` the DB/Redis clients are **still safe to use** for final cleanup (they are destroyed after the plugins);
   - `shutdown()` runs on the **main event loop thread**; blocking is forbidden there too.

### The right way for initAndStart to read config (pay-plugin pattern)

```cpp
void ${plugin_name}::initAndStart(const Json::Value &config)
{
    // 1. Scalars: get(key, default) always carries a fallback
    const std::string dbClientName = config.get("db_client", "default").asString();
    basePath_ = config.get("base_path", "/api/pay").asString();

    // 2. Sub-objects: check isObject() before using
    const Json::Value &reconcileCfg = config["reconcile"];
    if (reconcileCfg.isObject())
    {
        interval = reconcileCfg.get("interval_seconds", 0).asInt();
    }

    // 3. Optional numeric keys: dual guard of isMember + type assertion
    if (config.isMember("idempotency_ttl_seconds")
        && config["idempotency_ttl_seconds"].isInt64())
    {
        ttl = config["idempotency_ttl_seconds"].asInt64();
    }

    // 4. Optional infrastructure: verify the config key exists before calling getXxxClient — calling
    //    getRedisClient on an unconfigured name uses operator[] to insert an empty entry into
    //    the manager map and crashes on dereference at exit teardown (pay-plugin field pitfall)
    if (config.isMember("redis_client"))
    {
        redisClient_ = drogon::app().getRedisClient(config["redis_client"].asString());
    }
}
```

**Forbidden**:
- Bare `config["key"].asString()` (jsoncpp returns a default-constructed value when the key is missing — a silent error).
- Calling `getRedisClient`/`getDbClient` **unconditionally** for optional clients (see item 4 above).
- Silently ignoring outdated config keys — when an old schema is detected, emit an actionable migration error and `throw std::runtime_error` to refuse startup (pay-plugin's legacy key pattern).

## Role boundaries of the three (Plugin / Filter / Middleware)

The three must not be mixed — different roles, different registration, different lifecycles:

| Type | Purpose | Registration | Lifecycle |
|------|------|---------|---------|
| **Plugin** | System-level extension (connection pool, third-party SDK, global resources) | `plugins` array in the config file | Application level (initialized at startup, destroyed at shutdown) |
| **Filter** | Request interception (auth, rate limiting, input validation) | `app().registerFilter(...)` | Request level (chained per request) |
| **Middleware** | Global processing chain (logging, CORS, performance timing) | `app().registerMiddleware(...)` | Request level (spans all requests) |

**Forbidden**:
- A Plugin handling requests (use Filter / Middleware)
- A Filter doing global logic (use Middleware / Plugin)
- A Middleware initializing resources (use Plugin)

To generate a Filter use `drogon-gen-filter`; to generate a Middleware use `drogon-gen-middleware`.

## Code generation

### Class definition + header file

```cpp
// plugins/${plugin_name}.h
#pragma once
#include <drogon/Plugin.h>

class ${plugin_name} : public drogon::Plugin<${plugin_name}> {
  public:
    ${plugin_name}() = default;
    void initAndStart(const Json::Value &config) override;
    void shutdown() override;

    // Business interface (for other modules to call via getPlugin<...>())
    // expose the appropriate methods according to purpose
};
```

### initAndStart / shutdown implementation

```cpp
// plugins/${plugin_name}.cc
#include "${plugin_name}.h"

void ${plugin_name}::initAndStart(const Json::Value &config) {
    int maxConn = config.get("max_connections", 10).asInt();
    // Initialization (use std::async for slow work, do not block)
    LOG_INFO << "${plugin_name} started, max_connections=" << maxConn;
}

void ${plugin_name}::shutdown() {
    // clean up resources
    LOG_INFO << "${plugin_name} shut down";
}
```

### Config snippet

```json
{
  "plugins": [
    {
      "name": "${plugin_name}",
      "config": {
        // expand according to config_keys
      }
    }
  ]
}
```

## Dedicated EventLoopThread worker pattern (field-tested with pay-plugin)

**Why**: long-running/periodic tasks inside a plugin (reconciliation scans, certificate refresh, bulk push) must **never** run on the app's IO event loop — while the IO loop is occupied, every request stalls. `std::async`/bare `std::thread` also lack event-loop semantics (timers, serialized queue). The solution is for the plugin to own a `trantor::EventLoopThread` (pay-plugin field experience):

```cpp
// ${plugin_name}.h
#include <trantor/net/EventLoopThread.h>
std::unique_ptr<trantor::EventLoopThread> workerLoopThread_;
trantor::TimerId certRefreshTimerId_{0};   // remember the timer id, invalidate it at shutdown

// inside initAndStart:
workerLoopThread_ = std::make_unique<trantor::EventLoopThread>("${plugin_name}Worker");
workerLoopThread_->run();
auto *workerLoop = workerLoopThread_->getLoop();

// hang periodic tasks on the worker's loop (not app().getLoop())
startReconcileTimer(workerLoop);

// post one-shot startup hooks to the worker too, keeping the app's main loop free
workerLoop->runInLoop([this]() { /* warm-up / self-registration */ });
```

Tasks on the worker are naturally **serialized within that thread** (runInLoop queue semantics); lock-free access to plugin members is limited to data "touched only on the worker thread"; cross-thread sharing still needs callbacks/atomics.

## shutdown() graceful drain pattern (skeleton)

Goal: stop timers → stop intake → drain in-flight tasks on the worker → then tear down the thread (field-tested with pay-plugin):

```cpp
void ${plugin_name}::shutdown()
{
    // 1. First stop the business from producing new work (stop reconciliation/scheduling timers)
    stopTimers();

    if (workerLoopThread_)
    {
        auto *workerLoop = workerLoopThread_->getLoop();
        // 2. Invalidate the periodic timer (call invalidateTimer on its owning loop)
        if (certRefreshTimerId_)
        {
            workerLoop->invalidateTimer(certRefreshTimerId_);
            certRefreshTimerId_ = 0;
        }
        // 3. Stop external intake (channel/SDK stopAll)
        stopChannels();
        // 4. Drain sentinel: enqueue a set_value task at the tail of the queue; once the future
        //    is satisfied, all in-flight tasks queued before it have finished executing
        std::promise<void> drained;
        workerLoop->runInLoop([&drained]() { drained.set_value(); });
        drained.get_future().wait();     // wait() rather than get(): swallows nothing, throws nothing
        // 5. Thread teardown (EventLoopThread destructor joins)
        workerLoopThread_.reset();
    }
    else
    {
        stopChannels();
    }
}
```

Disciplines:
- `invalidateTimer` **must** be called on the loop that owns the timer (a timer on the worker is invalidated on the workerLoop).
- Drain with a `std::promise` + `runInLoop` sentinel (pay-plugin field experience); **never** guess when tasks finish with `sleep`/spin counting.
- `shutdown()` runs on the main loop thread (`HttpAppFrameworkImpl.cc:1053-1075`); the drain `wait()` must take bounded time (worker tasks should all be short), otherwise the teardown hangs.

## Loss of DrObject auto-registration in static libraries (the ensureLinked remedy)

A Plugin relies on `DrObject` static-initialization self-registration (`DrClassMap`). When plugin code is compiled into a **static library** and the host does not directly reference its symbols, the linker discards that object file — symptoms: `app().getPlugin<T>()` returns a null pointer, and although the plugin is declared in the config, `createPlugin` cannot find the class (pay-plugin field experience).

Remedy (pay-plugin field experience): put an externally linked anchor function in the library and call it on the first line of the host's `main()`:

```cpp
// inside the plugin library (pay-plugin pattern)
namespace ${namespace}
{
// referencing the plugin class forces the linker to keep this object file (along with the DrObject registration symbols)
void ensureLinked()
{
    static ${plugin_name} *volatile anchor = nullptr;
    (void)anchor;
}
}

// host main.cc
int main()
{
    ${namespace}::ensureLinked();   // static-link safety net, must be called first
    drogon::app().loadConfigFile("config.json");
    drogon::app().run();
}
```

Related rules:
- Controllers in a static-library plugin must **not** rely on `ADD_METHOD_TO` macro static registration (it gets discarded the same way); register programmatically with `app().registerHandler` (pay-plugin field experience: programmatic registration via `registerHttpHandlers()`).
- When generating a static-library-form plugin, **always** generate `ensureLinked()` as well and call it in the docs/main template ("optional but recommended" only if the host is 100% guaranteed to reference the plugin's symbols).

## Initialization ordering: plugin initialize vs BeginningAdvice

Source order (`HttpAppFrameworkImpl.cc:631-686`): `createDbClients/createRedisClients` → **all plugins' `initAndStart`** → routing init → **BeginningAdvices run in sequence** → `startListening()`. The division of labor distilled from 15 `registerBeginningAdvice` call sites across the authforge project (8 in main.cc + 7 in the library layer):

**Put inside the plugin's `initAndStart`** (clients available, no full route table needed):
- Build DB/Redis client references, construct service objects (pay-plugin does all of this inside initAndStart)
- Start periodic tasks / the worker
- Config validation and fail-fast

**Must wait for BeginningAdvice** (by then all plugins are initialized and all routes registered):
- **getPlugin<T>() to fetch plugin pointers and wire** them into controllers/filters — "must happen after plugin construction" (authforge comment: `wireControllerPluginDependencies`, registered after controller registration in callback order)
- **Consistency checks that depend on the full route table** — e.g. comparing the scope/permission registry against `getHandlersInfo()`, with `LOG_FATAL` to block shipping in a broken state (authforge: `ResourceScopeRegistry::runConsistencyCheck`, whose comment states "runs inside run() (after registerAllControllers) so getHandlersInfo() is fully populated")
- Runtime status reporting that depends on "listening has started / the main loop is running"

Additional disciplines:
- BeginningAdvices run in **registration order** (authforge comment; the vector is iterated at `HttpAppFrameworkImpl.cc:675`); wiring with dependencies **must** be registered in dependency order.
- Code in `main()` **before** `run()` must **not** call `getPlugin`/`getDbClient` (neither plugins nor clients exist yet).

## Key rules

1. A Plugin inherits `drogon::Plugin<T>` and implements `initAndStart` + `shutdown`.
2. `initAndStart` is called synchronously inside `app().run()` (before event loops start) — **never** block; use `std::async` for slow work.
3. Config is declared via the `plugins` array of `config.json`; the `config` field is passed to `initAndStart`.
4. Business code uses `app().getPlugin<T>()` (returns `T*`, `HttpAppFramework.h:219`; or `app().getSharedPlugin<T>()` for `std::shared_ptr<T>`, `:238`) to get the singleton; **never** manually `new`.
5. A Plugin does not handle requests; use a Filter for request interception, a Middleware for the global processing chain.
6. Lifecycle: the DB/Redis clients are already available at `initAndStart` time; `shutdown()` runs on the main loop thread in reverse initialization order and the DB/Redis clients still exist then — **never** tear the clients down first inside shutdown.
7. Hang long tasks/timers on the plugin's own `trantor::EventLoopThread`; **never** occupy the app's event loop.
8. Drain in `shutdown()` with a promise sentinel + `invalidateTimer`; **never** guess with `sleep`.
9. Static-library plugins **must** provide `ensureLinked()` and call it in main; controller registration goes through `registerHandler`.
10. Put logic that needs plugin-pointer wiring or the full route table in BeginningAdvice, registered in dependency order.

## Forbidden Patterns

- **Never** block inside `initAndStart` (it runs synchronously inside `app().run()`, before event loops start); push slow initialization to `std::async` or the thread pool.
- **Never** call `getPlugin` / `getDbClient` before `run()` (plugins and clients do not exist yet).
- **Never** tear the DB/Redis clients down first inside `shutdown()` — the clients still exist at that point; clean up in reverse initialization order.
- **Never** occupy the app's global event loop with long tasks/timers; use the plugin's own `trantor::EventLoopThread`.
- **Never** guess drain completion with `sleep`; use a promise sentinel + `invalidateTimer`.
- **Never** manually `new Plugin()` in business code; use `app().getPlugin<T>()`.
- **Never** rely on implicit auto-registration of a static-library plugin — **always** provide `ensureLinked()` and call it in `main`.

## Error handling

- `plugin_name` empty: return an error message
- `purpose` empty: return an error message
- `config_keys` invalid format: return an error message
