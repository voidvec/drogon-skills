# drogon-gen-rate-limiter Implementation Guide
All APIs/fields were verified against the drogon v1.9.14 source (RateLimiter.h, plugins/Hodor.h, lib/src/Hodor.cc); production practice is drawn from authforge and pay-plugin.

## 1. Parameter validation and approach selection
- Missing or zero `capacity` → error (in Hodor, 0 means "unlimited", Hodor.cc:9); `time_unit` must be a positive integer number of seconds (Hodor.cc:71). `scope=user` keyed by session → you must call `app().enableSession(...)` first (HttpAppFramework.h:887); Hodor has no built-in session-based rate limiting — the user dimension relies on `setUserIdGetter` to obtain the id (Hodor.h:99-103).
- `multi_instance=true` → go straight to Option C: with in-memory limiting, each instance counts independently under multi-instance deployment. Selection guide: **Option A, Hodor** — configuration only, globally effective, tiered quotas (default recommendation); **Option B, programmatic** — local rate limiting, custom keys, chainable with Filters; **Option C, Redis** — global limits across multi-instance deployments.

## 2. Option A: the Hodor plugin (recommended default)
When to choose it: site-wide or per-route-prefix rate limiting without writing code (both authforge and pay-plugin use it this way). Full form of the `plugins` array entry in config.json (each field checked against Hodor.cc):

```json
{
    "name": "drogon::plugin::Hodor", "dependencies": [],
    "config": {
        "algorithm": "token_bucket",
        "urls": ["^/api/.*"],
        "time_unit": 60,
        "capacity": 5000,
        "ip_capacity": 30,
        "user_capacity": 10,
        "use_real_ip_resolver": false,
        "multi_threads": true,
        "rejection_message": "Too Many Requests",
        "limiter_expire_time": 600,
        "trust_ips": ["127.0.0.1"],
        "sub_limits": [{ "urls": ["^/api/pay/create$"], "ip_capacity": 20 }]
    }
}
```

| Field | Meaning/value | Default | Source |
|---|---|---|---|
| algorithm | "token_bucket"/"fixed_window"/"sliding_window" | "token_bucket" | Hodor.cc:69-70 |
| urls | array of path regexes; empty = all URLs | empty | Hodor.cc:10-24 |
| time_unit | time unit (seconds) | 60 | Hodor.cc:71 |
| capacity | global capacity; 0 = unlimited | 0 | Hodor.cc:9 |
| ip_capacity | per-IP capacity; 0 = unlimited | 0 | Hodor.cc:43 |
| user_capacity | per-user capacity; requires setUserIdGetter | 0 | Hodor.cc:54 |
| use_real_ip_resolver | when true, RealIpResolver must be added to dependencies | false | Hodor.cc:75 |
| multi_threads | when true, SafeRateLimiter is wrapped internally | true | Hodor.cc:73, 28-41 |
| rejection_message | body of the default plain-text 429 response | "Too many requests" | Hodor.cc:78-79 |
| limiter_expire_time | expiry in seconds for IP/user limiters | 600 (lower bound time_unit×3) | Hodor.cc:81-84 |
| sub_limits | sub-policies {urls,capacity,ip_capacity,user_capacity} | empty | Hodor.cc:86-107 |
| trust_ips | IP/CIDR allowlist; matches pass through directly | empty | Hodor.cc:109-117, 136-139 |

**Path regexes (source-verified)**: the `urls` entries are joined with `|` into an alternation regex `(a)|(b)` and matched against `req->path()` with `std::regex_match` as a **full-string match** (Hodor.cc:16-21, 142) — hence `^/api` does not match `/api/x`; write `^/api/.*`, and the trailing `$` may be omitted. Each `sub_limits` entry's `urls` must be non-empty with at least one capacity > 0, otherwise the whole entry is skipped with LOG_ERROR (Hodor.cc:91-104); the main policy is checked first, then sub_limits in order — exceeding any tier yields 429 (Hodor.cc:233-247).

**Custom 429 response (the authforge pattern)**: the default rejection response is plain text + k429 with no CORS headers (Hodor.cc:76-80), so the browser only shows a cross-origin error. Production practice: once the plugin is ready, attach `setRejectResponseFactory` with a unified error envelope + CORS headers:

```cpp
drogon::app().registerBeginningAdvice([]() {  // runs after the plugin is constructed
    try {
        drogon::app().getPlugin<drogon::plugin::Hodor>()->setRejectResponseFactory(
            [](const drogon::HttpRequestPtr &req) -> drogon::HttpResponsePtr {
                Json::Value body;  // unified error envelope
                body["code"] = "VALIDATION_RATE_LIMITED";
                body["request_id"] = req->getHeader("X-Request-Id");
                auto resp = drogon::HttpResponse::newHttpJsonResponse(body);
                resp->setStatusCode(drogon::k429TooManyRequests);
                resp->addHeader("Retry-After", "60");
                const auto &origin = req->getHeader("Origin");  // keep CORS headers
                if (!origin.empty()) resp->addHeader("Access-Control-Allow-Origin", origin);
                return resp;
            });
    } catch (const std::exception &) { LOG_INFO << "Hodor not loaded by this config"; }
});
```

Note: `user_capacity` only takes effect if `setUserIdGetter` was called after startup; when userId is empty, this dimension passes through directly (Hodor.cc:184-189) — authforge configured user_capacity without setting a getter, so this dimension was effectively inactive (a real-world pitfall).

## 3. Option B: programmatic RateLimiter
When to choose it: rate limiting for local routes, counting with business keys (session/tenant), or chaining with other Filters. Enum `RateLimiterType::kFixedWindow / kSlidingWindow / kTokenBucket` (RateLimiter.h:10-15); `newRateLimiter(type, capacity, timeUnit)` defaults to 60 seconds (RateLimiter.h:42-45); check with `isAllowed()` (RateLimiter.h:52).

**SafeRateLimiter is mandatory**: with multiple IO threads, the same limiter is called concurrently by several event loop threads and the bare implementation is not thread-safe; SafeRateLimiter serializes access with a mutex (RateLimiter.h:56-74), and Hodor wraps it the same way when multi_threads=true (Hodor.cc:28-41). Filter template (per-IP token bucket, 30 requests per 60 seconds):

```cpp
class RateLimitFilter : public drogon::HttpFilter<RateLimitFilter> {
  public:
    void doFilter(const drogon::HttpRequestPtr &req, drogon::FilterCallback &&fcb,
                  drogon::FilterChainCallback &&fccb) override {
        const std::string ip = req->peerAddr().toIp();
        drogon::RateLimiterPtr limiter;
        {
            std::lock_guard<std::mutex> lock(mutex_);
            auto &slot = limiters_[ip];  // production needs expiry cleanup (Hodor uses CacheMap, Hodor.cc:46-52)
            if (!slot)                   // must be Safe-wrapped: shared across event loop threads
                slot = std::make_shared<drogon::SafeRateLimiter>(
                    drogon::RateLimiter::newRateLimiter(
                        drogon::RateLimiterType::kTokenBucket, 30,
                        std::chrono::seconds(60)));
            limiter = slot; }
        if (limiter->isAllowed()) { fccb(); return; }  // allow: continue the filter chain
        Json::Value body;  body["code"] = "RATE_LIMITED";
        auto resp = drogon::HttpResponse::newHttpJsonResponse(body);  // over limit: 429
        resp->setStatusCode(drogon::k429TooManyRequests);
        const auto &origin = req->getHeader("Origin");  // 429 carries CORS headers too
        if (!origin.empty()) resp->addHeader("Access-Control-Allow-Origin", origin);
        fcb(resp);                                      // reject: exactly one callback
    }
  private:
    std::map<std::string, drogon::RateLimiterPtr> limiters_;
    std::mutex mutex_;
};
```

The per-loop lock-free pattern (briefly): `IOThreadStorage<RateLimiterPtr>` gives each IO thread one slot (slotted by `getThreadNum()+1`; must be constructed after `setThreadNum`, IOThreadStorage.h:66-82), `init()` builds a bare limiter for each slot, and `getThreadData()->isAllowed()` in doFilter is accessed only by this event loop's thread (IOThreadStorage.h:97-102) → no SafeRateLimiter, no locks; the trade-off is that total quota scales with thread count, so capacity must be divided by the thread count.

## 4. Option C: Redis distributed rate limiting (multi-instance deployments)
When to choose it: multi-instance/multi-process deployments that need a global limit (INCR+EXPIRE fixed window). Callback signatures: RedisClient.h:128, RedisResult.h:127, RedisException.h:67.

```cpp
auto cb = std::make_shared<drogon::FilterCallback>(std::move(fcb));
auto ccb = std::make_shared<drogon::FilterChainCallback>(std::move(fccb));
const std::string key = "rl:" + req->peerAddr().toIp();
drogon::app().getRedisClient()->execCommandAsync(
    [cb, ccb, key](const drogon::nosql::RedisResult &r) {
        if (r.asInteger() == 1)  // first request in the window: add EXPIRE so the key cannot live forever
            drogon::app().getRedisClient()->execCommandAsync(
                [key](const drogon::nosql::RedisResult &) {},
                [](const std::exception &e) { LOG_ERROR << e.what(); },
                "expire %s %d", key.c_str(), 60);
        if (r.asInteger() <= 100) { (*ccb)(); return; }  // branch one: allow
        auto resp = drogon::HttpResponse::newHttpResponse();
        resp->setStatusCode(drogon::k429TooManyRequests); (*cb)(resp);  // branch two: reject
    },
    [ccb](const std::exception &e) {
        LOG_ERROR << "redis limiter: " << e.what();
        (*ccb)();  // exception branch: explicit fail-open, never swallow the callback
    },
    "incr %s", key.c_str());
```

Dual-callback discipline: once fcb/fccb have been moved into the async callbacks, on success and on exception **every path invokes exactly one of the two, exactly once** — do not call again after an early return, the exception branch must degrade explicitly (fail-open or 429 fail-close), and swallowing without calling is forbidden.

## Forbidden Patterns
1. Multiple event loop threads sharing a RateLimiterPtr that is **not SafeRateLimiter** — data race; it must be Safe-wrapped (RateLimiter.h:56-74) or owned per-loop.
2. Misspelled Hodor fields (this version has only the 12 real fields in the table above): the actual key is `trust_ips` (Hodor.cc:109); the error message at Hodor.cc:112 mistakenly says trusted_ips — do not be misled; `per_ip_traffics`/`use_token_bucket`/`session_limit`/`remap_address` do not exist — they are from old versions or invented; a misspelled `algorithm` (e.g. "tokenBucket") does not error and silently falls back to the token bucket (RateLimiter.h:17-24); `time_unit` is an integer number of seconds, not a "60s" string.
3. Rate-limited 429 responses losing CORS headers — the browser reports the 429 as a cross-origin failure and the frontend cannot read the body; add `Access-Control-Allow-Origin` in the setRejectResponseFactory/Filter rejection branches (if site-wide CORS is already added via registerPreSendingAdvice, 429 responses also pass through that chain, HttpServer.cc:801).
4. Session-dimension rate limiting forgetting `app().enableSession(...)` (HttpAppFramework.h:887) — the session is not active and all sessionId-based rate limit keys degrade.
5. Two cases of silent no-ops: `user_capacity` configured but `setUserIdGetter` never called — that dimension passes through directly (Hodor.cc:184-189); urls regex not covering the full path (e.g. `^/api`) — the full-string regex_match does not match, so limiting never triggers (Hodor.cc:142).
