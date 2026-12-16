---
name: drogon-gen-coroutine-handler
description: Use when you need to write drogon coroutine handlers / coroutine middleware / coroutine ORM calls; generates correct Task/AsyncTask usage (bare handler params passed by value).
license: MIT
---

# drogon-gen-coroutine-handler

Generates drogon coroutine code: handlers, coroutine middleware (`HttpCoroMiddleware`), coroutine ORM/Redis/HttpClient calls.

## When to use

Use when the project has coroutines enabled (`USE_COROUTINE=ON`) and you need to write async handlers / middleware.

## Input parameters

- `kind`: `handler` / `middleware` / `orm_call` / `http_call`
- `return_type`: handler return type (`Task<HttpResponsePtr>` / `AsyncTask`), only valid when `kind=handler`
- `class_name`: class name (only for `kind=middleware`)

## Output

1. Coroutine code (correct return type, `co_await`, try/catch fallback)
2. **Params passed by value** (bare handler) or by reference allowed (coroutine middleware; the framework already copies)
3. Reminder that `AsyncTask` needs try/catch (otherwise an unhandled exception calls `std::terminate`)

## Example

```
/drogon-gen-coroutine-handler kind=handler return_type=Task<HttpResponsePtr>
/drogon-gen-coroutine-handler kind=middleware class_name=AuthMiddleware
```

## Reference
See `references/code-guide.md` for the detailed implementation guide (return type comparison, parameter lifetime comparison, code templates, Forbidden Patterns). Read it before generating code.
