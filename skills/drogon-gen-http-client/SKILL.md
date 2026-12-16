---
name: drogon-gen-http-client
description: Use when you need to make outbound HTTP requests from a drogon app (async callback / coroutine / reverse-proxy forward); generates code with ReqResult checks and timeout handling.
license: MIT
---

# drogon-gen-http-client

Generates drogon `HttpClient` outbound request code.

## When to use

Use when you need to send HTTP requests from a drogon app to external services (calling third-party APIs, inter-service calls, reverse proxy).

## Input parameters

- `mode`: `async` / `coro` / `forward` (reverse proxy)
- `target`: target address (e.g. `http://api.example.com`)
- `method`: HTTP method (default `Get`)
- `timeout`: timeout in seconds (optional, default `0` = no timeout)

## Output

1. `HttpClient::newHttpClient(...)` creation + request construction
2. Async callback (with `ReqResult` check), or coroutine `sendRequestCoro` (with timeout exception handling), or `app().forward`
3. Reminder that the synchronous `sendRequest` must not be used (deadlock)

## Example

```
/drogon-gen-http-client mode=async target=http://api.example.com method=Get
/drogon-gen-http-client mode=forward target=http://backend:8080
```

## Reference
See `references/code-guide.md` for the detailed implementation guide (API signatures, code templates, Forbidden Patterns). Read it before generating code.
