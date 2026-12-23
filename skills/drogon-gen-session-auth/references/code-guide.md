# drogon-gen-session-auth Implementation

## Input parsing

Extract from user input:
- `route`: route path (required, e.g. `/login`, `/logout`)
- `auth_mode`: `login` / `logout` / `check` (required)
- `user_field`: session key for user id (optional, default `userId`)

## Forbidden Patterns

- `session->operator[](key)` — **Session has no `operator[]` at all** in Session.h; this does not compile (it is not "runs but is dangerous"). The source of this misconception is `HttpViewData`: that class does have `std::any &operator[]` (HttpViewData.h:130), Session does not. Reading uses `getOptional<T>()`/`get<T>()`, writing uses `modify<T>()`.
- Calling `req->session()` without `app().enableSession(...)` first — undefined.
- Writing session **after** `callback(resp)` — cookie won't be set on current response.
- Storing large blobs (file bytes, big JSON) in session — session is in-memory (`CacheMap`, SessionManager.cc:50).

## Key APIs (source-checked)

| API | Signature | Source |
|-----|-----------|--------|
| enable session | `app().enableSession(size_t timeout=0)` | HttpAppFramework.h |
| get session | `req->session()` → `SessionPtr` | HttpRequest.h |
| typed get | `session->getOptional<T>(key)` → `std::optional<T>` | Session.h |
| typed modify | `session->modify<T>(key, [](T&){})` | Session.h:107 |
| insert (no overwrite) | `session->insert(key, value)` | Session.h:155 |
| erase | `session->erase(key)` | Session.h:178 |
| anti-fixation | `session->changeSessionIdToClient()` | Session.h:220 |

Underlying map is `std::map<std::string, std::any>` (Session.h:34, **not** unordered_map).

## Code templates

### login

```cpp
app().registerHandler("/login",
    [](const HttpRequestPtr &req,
       std::function<void(const HttpResponsePtr &)> &&callback) {
        auto user = req->getParameter("user");
        auto passwd = req->getParameter("passwd");
        if (checkCredentials(user, passwd)) {
            req->session()->insert("userId", userId);          // M.3 typed insert (userId must be std::string, matching the check template's read-side type)
            req->session()->changeSessionIdToClient();          // M.4 anti-fixation
            auto resp = HttpResponse::newHttpResponse();
            resp->setBody("ok");
            callback(resp);                                     // session written before callback
        } else {
            auto resp = HttpResponse::newHttpResponse();
            resp->setStatusCode(k401Unauthorized);
            callback(resp);
        }
    },
    {Post});
```

### logout

```cpp
app().registerHandler("/logout",
    [](const HttpRequestPtr &req,
       std::function<void(const HttpResponsePtr &)> &&callback) {
        req->session()->erase("userId");
        auto resp = HttpResponse::newHttpResponse();
        resp->setBody("logged out");
        callback(resp);
    },
    {Post});
```

### check (gate)

```cpp
app().registerHandler("/profile",
    [](const HttpRequestPtr &req,
       std::function<void(const HttpResponsePtr &)> &&callback) {
        // reads the key written by login; the static type must also match the write-time type
        auto userId = req->session()->getOptional<std::string>("userId");
        if (!userId) {
            auto resp = HttpResponse::newHttpResponse();
            resp->setStatusCode(k401Unauthorized);
            callback(resp);
            return;
        }
        auto resp = HttpResponse::newHttpResponse();
        resp->setBody("profile");
        callback(resp);
    },
    {Get});
```

### Startup chain reminder

```cpp
app().enableSession(1200)   // M.1 — required before any req->session() works
    .addListener("0.0.0.0", 8080)
    .run();
```

## Cookie security (source-checked against v1.9.14)

### Cookie construction and the addCookie overloads

The `Cookie` constructor signature is `Cookie(std::string key, std::string value)` (`Cookie.h:39-42`, plus `Cookie() = default`). `HttpResponse::addCookie` has three overloads (`HttpResponse.h:272-277`):

```cpp
virtual void addCookie(const std::string &key,
                       const std::string &value) = 0;                        // :272-273
virtual void addCookie(const Cookie &cookie) = 0;                            // :276
virtual void addCookie(Cookie &&cookie) = 0;                                 // :277
```

**Never hand-assemble Set-Cookie strings** (`resp->addHeader("Set-Cookie", "k=v; Path=/; ...")`):
- `;`, `,`, spaces and non-ASCII bytes in the value are not escaped per RFC 6265, producing malformed cookies;
- attribute concatenation order/case is error-prone; `Cookie::cookieString()` (`Cookie.h:174`, implemented in `Cookie.cc`) already handles the space/semicolon serialization of each attribute.
- When one response must send multiple cookies, **always** call `addCookie(Cookie)` separately; **never** merge them into one header.
- The two-arg `addCookie(key, value)` is only fit for attribute-less temporary cookies; login-state cookies carrying security attributes **must** use the `Cookie` object three-arg form.

### Attribute setters and defaults (source-checked)

| Method | Signature | Default (member initializer) | Source |
|------|------|---------------------|--------|
| setHttpOnly | `void setHttpOnly(bool only)` | **`httpOnly_{true}` — HttpOnly by default** | Cookie.h:66, :418 |
| setSecure | `void setSecure(bool secure)` | `secure_{false}` | Cookie.h:74, :419 |
| setSameSite | `void setSameSite(SameSite sameSite)` | `sameSite_{SameSite::kNull}` | Cookie.h:154, :426 |
| setPartitioned | `void setPartitioned(bool partitioned)` | `partitioned_{false}` | Cookie.h:162, :420 |
| setMaxAge | `void setMaxAge(int value)` | `maxAge_{}` (nullopt, no Max-Age emitted) | Cookie.h:146, :425 |
| setExpiresDate | `void setExpiresDate(const trantor::Date &date)` | `expiresDate_` = int64 max (never expires) | Cookie.h:58, :417 |
| setPath | `void setPath(const std::string &)` / `void setPath(std::string &&)` | empty | Cookie.h:98/:106 |
| setDomain | `void setDomain(const std::string &)` / `void setDomain(std::string &&)` | empty | Cookie.h:82/:90 |

Note: the expiration method is **`setExpiresDate`** (takes `trantor::Date`); there is no `setExpires`.

### SameSite enum and Secure interplay (source behavior)

```cpp
enum class SameSite { kNull, kLax, kStrict, kNone };   // Cookie.h:45-51
```

Three source-level interactions, relied on directly when generating code:
1. **`SameSite=None` automatically appends `Secure` on serialization** (`Cookie.cc:60-64`, comment intent "Cookies with SameSite=None must now also specify the Secure") — modern browsers reject None without Secure.
2. **`setPartitioned(true)` automatically `setSecure(true)`** (`Cookie.h:162-169`; CHIPS partitioned cookies must be Secure).
3. `Secure` attribute output condition: `secure_ && sameSite_ != kNone`, or `partitioned_` (`Cookie.cc:72-74`).
4. String-to-enum conversion uses `Cookie::convertString2SameSite("Lax")` (case-insensitive, `Cookie.h:376-393`) — the `app.session_same_site` key in `config.json` goes through it (`"Null"`/`"Lax"`/`"Strict"`/`"None"`, `ConfigLoader.cc:270-274`).

Discipline:
- Public-internet login-state cookies **must** use `setSecure(true)` (sent over HTTPS only) + `setSameSite(kLax)` (the default balance against CSRF); use `kNone` only for cross-site iframe scenarios (Secure is added automatically).
- `setHttpOnly(false)` is a hardening-to-loosening move — turn it off only when JS genuinely needs to read the cookie (e.g. the frontend reading its own non-sensitive marker); for login state, turning it off is **forbidden**.
- `kStrict` breaks login-state carrying when arriving from external links; generally reserved for ultra-sensitive backends.

### Complete login-state cookie template (Secure + HttpOnly + SameSite=Lax + MaxAge)

```cpp
#include <drogon/Cookie.h>
#include <drogon/HttpResponse.h>

// after successful login (after session writes and changeSessionIdToClient, before callback):
drogon::Cookie cookie("remember_token", token);
cookie.setHttpOnly(true);                  // true by default; written explicitly for clarity
cookie.setSecure(true);                    // sent over HTTPS only
cookie.setSameSite(drogon::Cookie::SameSite::kLax);
cookie.setMaxAge(7 * 24 * 3600);           // 7 days
cookie.setPath("/");
// cookie.setDomain("example.com");        // set only when sharing across subdomains
resp->addCookie(std::move(cookie));        // rvalue overload, avoids a copy

// logout/invalidation: same key, MaxAge=0 (expires immediately) + empty/old value
drogon::Cookie kill("remember_token", "");
kill.setPath("/");                          // Path must match issuance so the cookie gets overwritten
kill.setMaxAge(0);
resp->addCookie(std::move(kill));
```

Notes:
- The session cookie's own attributes are not hand-written — they are controlled by the startup chain `app().enableSession(timeout, sameSite, cookieKey, maxAge)` (`HttpAppFramework.h`; config keys `app.session_same_site`/`session_cookie_key`/`session_max_age`, `ConfigLoader.cc:266-276`).
- **Never** put user-controlled raw input in a cookie value (a value containing `\r\n`/`;` creates a header-injection surface via cookieString); if you must include one, encode first (base64/urlencode).

## Key rules

1. Use `getOptional<T>` / `modify<T>` — never `operator[]` (Session has no `operator[]` at all; writing it is a compile error). Reads and writes must be paired: same key + same static type. When the key does not exist or `typeid(T) != it->second.type()`, `getOptional<T>` only logs `LOG_ERROR << "Bad type"` and returns `std::nullopt` (`Session.h:78-92`), **no exception is thrown** — so a judgment like "cannot read it means not logged in" must use `if (!opt)`; a silent `value_or(...)` fallback would carry a mistyped key all the way through as not-logged-in.
2. Call `changeSessionIdToClient()` after successful login.
3. Finish all session writes **before** `callback(resp)`.
4. `enableSession` must be in the startup chain.
5. Set-Cookie always goes through `addCookie(Cookie)`; hand-assembling Set-Cookie strings is **forbidden**.
6. Login-state cookie template: `Secure + HttpOnly + SameSite=Lax + MaxAge`; `SameSite::kNone` automatically carries Secure (source behavior), `setPartitioned(true)` automatically carries Secure.

## Error handling

- `route` empty: return error
- `auth_mode` invalid: list valid modes
