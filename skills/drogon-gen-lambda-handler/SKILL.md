---
name: drogon-gen-lambda-handler
description: Use when you need modern lambda inline routing with app().registerHandler; generates code with {N} path parameter binding and constraints that mix verbs and middleware names.
license: MIT
---

# drogon-gen-lambda-handler

Generates modern lambda routing code based on `app().registerHandler` (no controller class needed).

## When to use

Use when you need to register a route quickly (without defining an `HttpController` subclass). This is the recommended style in v1.9.x. Pick either this or the classic macro style (`HttpController`+`METHOD_ADD`, via `drogon-create-controller`); do not mix them.

## Input parameters

- `path`: route path (e.g. `/hello?username={1}`, supports `{N}` positional parameters)
- `methods`: list of HTTP methods (e.g. `Get,Post`)
- `middlewares`: list of middleware/filter names (optional, e.g. `AuthMiddleware,LogFilter`)
- `regex`: whether this is a regex route (`true`/`false`, default `false`)

## Output

1. `registerHandler` / `registerHandlerViaRegex` registration code
2. The correct lambda signature (path parameters injected in order)
3. constraints mixing verbs + middleware names

## Example

```
/drogon-gen-lambda-handler path=/hello?username={1} methods=Get
/drogon-gen-lambda-handler path=/api/data methods=Post middlewares=AuthMiddleware
```

## Reference
See `references/code-guide.md` for the detailed implementation guide (path parameter semantics, code templates, Forbidden Patterns). Read it before generating code.
