---
name: drogon-gen-middleware
description: Use when you need a global request processing chain (logging / CORS / performance timing); generates the drogon Middleware class and registration code.
license: MIT
---

# drogon-gen-middleware

Generates a drogon Middleware (global request processing chain) class and its registration code.

## When to use

Use this skill to generate drogon-convention-compliant Middleware code whenever global request processing (logging, CORS, performance timing) is needed.

## Input parameters

- `middleware_name`: Middleware class name
- `middleware_type`: Type (`logging`, `cors`, `timing`)
- `modify_response`: Whether to modify the response (`true`/`false`, default `false`)

## Output

1. Middleware class header file (inherits `HttpMiddleware<ClassName, false>`)
2. `invoke()` implementation (correct chained call to `nextCb(callback)`)
3. `registerMiddleware()` registration code

## Example

```
/drogon-gen-middleware middleware_name=LogMiddleware middleware_type=logging
```

Generates a request-logging Middleware.

## Reference file
For the detailed implementation guide see `references/code-guide.md` (parameter validation, code templates, Forbidden Patterns). Read that file before generating code.
