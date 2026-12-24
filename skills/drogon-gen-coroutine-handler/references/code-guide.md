# drogon-gen-coroutine-handler Implementation

## Input parsing

Extract:
- `kind`: `handler` / `middleware` / `orm_call` / `http_call` (required)
- `return_type`: `Task<HttpResponsePtr>` / `AsyncTask` (only for `kind=handler`)
- `class_name`: (only for `kind=middleware`)

## Forbidden Patterns

- Using coroutine APIs without confirming `__cpp_impl_coroutine` defined AND CMake `USE_COROUTINE=ON`.
- Bare coroutine handler (`Task*`/`AsyncTask`) with **reference** params — Use-After-Free after suspend/resume.
- `AsyncTask` without try/catch — uncaught exception calls `std::terminate`.
- Deriving coroutine middleware from `HttpMiddleware<T,false>` — must be `HttpCoroMiddleware<T,false>`.
- Calling `nextCb(callback)` syntax on `MiddlewareNextAwaiter` — coroutine uses `co_await next`.

## Return type semantics

| Return | Use | Exception behavior | Response delivery |
|--------|-----|--------------------|-------------------|
| `Task<HttpResponsePtr>` | handler returning response | propagates, awaitable | framework |
| `Task<>` | general async task | propagates | caller |
| `AsyncTask` | fire-and-forget | **uncaught → std::terminate** | caller |

Prefer `Task<HttpResponsePtr>`.

## Parameter lifetime — critical

| Scenario | `req` / `callback` passing | Reason |
|----------|---------------------------|--------|
| Bare coroutine handler (`Task*` / `AsyncTask`) | **by value** | reference dangles after resume |
| Callback handler (`void`) | reference / `&&` | never suspends |
| Coroutine middleware `HttpCoroMiddleware::invoke` | **reference ok** | framework `async_run` lambda captures req/nextCb/mcb by value (HttpMiddleware.h:121-124) |

Evidence: official `examples/redis_cache/controllers/SlowCtrl.cc` — callback `hello` uses `const HttpRequestPtr &req`; coroutine `observe` uses `HttpRequestPtr req` (by value).

## Code templates

### handler (Task<HttpResponsePtr>, params by value)

```cpp
drogon::Task<HttpResponsePtr> getUser(int id) {
    try {
        auto client = app().getDbClient();
        auto r = co_await client->execSqlCoro("SELECT name FROM users WHERE id=$1", id);
        auto resp = HttpResponse::newHttpResponse();
        resp->setBody(r.empty() ? "none" : r[0]["name"].as<std::string>());
        co_return resp;
    } catch (const std::exception &e) {
        LOG_ERROR << e.what();
        auto resp = HttpResponse::newHttpResponse();
        resp->setStatusCode(k500InternalServerError);
        resp->setBody("Internal server error");
        co_return resp;
    }
}
```

### handler (AsyncTask — must catch, params by value)

```cpp
drogon::AsyncTask observe(
    HttpRequestPtr req,                                        // by value
    std::function<void(const HttpResponsePtr &)> callback,     // by value
    std::string userid) {                                      // by value
    try {
        // ... co_await ...
        callback(resp);
    } catch (const std::exception &e) {
        LOG_ERROR << e.what();
        callback(HttpResponse::newNotFoundResponse());
    }
    co_return;
}
```

### middleware (HttpCoroMiddleware — reference ok, framework catches)

```cpp
class ${class_name} : public drogon::HttpCoroMiddleware<${class_name}, false> {
  public:
    drogon::Task<drogon::HttpResponsePtr> invoke(
        const drogon::HttpRequestPtr &req,
        drogon::MiddlewareNextAwaiter &&next) override {
        LOG_INFO << "before: " << req->path();
        auto resp = co_await next;        // awaits downstream response
        resp->addHeader("X-Tag", "ok");
        co_return resp;
    }
};

// Register in main():
// app().registerMiddleware(std::make_shared<${class_name}>());
```

### http_call (coroutine client — must catch timeout)

```cpp
auto resp = co_await client->sendRequestCoro(req, 5.0);  // throws HttpException on timeout
```

### forward (coroutine reverse proxy)

The coroutine reverse proxy uses `app().forwardCoro(req, hostString [, timeout])`, avoiding a hand-rolled client + manual header copy. **`hostString` must carry a scheme prefix** (`http://host:port` or `https://host:port`): `HttpClientImpl.cc:175-188` parses host and port only when the beginning matches `https://` / `http://`; otherwise it **returns directly** — a bare `"host:port"` yields a client with neither host nor port set, the request always fails and there is no error message at all. The third parameter is `timeout` (seconds, double, 0 = use default), **not a port** (the HttpAppFramework.h forward family has the same shape):

```cpp
// bare coroutine params must be by value: after co_await suspends, the handler stack frame has exited and references dangle (see Key rules item 2)
drogon::Task<HttpResponsePtr> proxy(HttpRequestPtr req) {
    try {
        auto resp = co_await app().forwardCoro(req, "http://backend.example.com:8080");
        co_return resp;
    } catch (const std::exception &e) {
        LOG_ERROR << "forward failed: " << e.what();
        auto resp = HttpResponse::newHttpResponse();
        resp->setStatusCode(k502BadGateway);
        resp->setBody("Upstream error");
        co_return resp;
    }
}
```

## Key rules

1. Confirm `USE_COROUTINE=ON` before generating coroutine code.
2. Bare coroutine handler: pass `req`/`callback` by value (`Task<HttpResponsePtr>` handlers take no `callback` parameter — `HttpBinder.h:417-423`); coroutine middleware: reference is fine.
3. `AsyncTask` body must be wrapped in try/catch.
4. Coroutine middleware derives from `HttpCoroMiddleware<T,false>`, await `next`.
5. Coroutine WebSocket controllers (drogon >= v1.9.14): derive from `WebSocketCoroController<T>` with `WS_CORO_PATH_*` macros (see the `drogon-gen-websocket` skill for template and caveats) instead of writing `co_await` directly inside callback-style `WebSocketController<T>`.
6. Concurrency helpers in `drogon/utils/coroutine.h`: `when_all(tasks...)` / `when_all(std::vector<Task<T>>)` / `when_all(std::vector<Task<void>>)` (`coroutine.h:1187-1203`), `queueInLoopCoro(loop, task)` (`:1005-1009`), and coroutine-friendly `drogon::Mutex` (`:1011-1185`).

## Error handling

- `kind` invalid: list valid kinds.
- `kind=handler` without `return_type`: default to `Task<HttpResponsePtr>`.
