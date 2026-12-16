---
name: drogon-gen-advice
description: Use when you need to insert an advice (one of the 11 built-in advices: pre/post routing, pre/post handling, pre-sending, etc.) into the request lifecycle; generates AOP registration code.
license: MIT
---

# drogon-gen-advice

Generates drogon AOP (aspect-oriented) Advice registration code. drogon provides 11 built-in advices.

## When to use

Use this skill whenever cross-cutting logic needs to be inserted (unified logging, security interception, response header injection, connection-level access control, session lifecycle monitoring).

## Input parameters

- `advice_type`: advice type, one of:
  - `sync` (synchronous interception, returning a non-empty resp short-circuits)
  - `pre_routing_obs` / `pre_routing_int` (observe/intercept)
  - `post_routing_obs` / `post_routing_int`
  - `pre_handling_obs` / `pre_handling_int`
  - `post_handling` (observe)
  - `pre_sending` (observe, includes static responses)
  - `http_response_creation`
  - `beginning`
  - `new_connection`
  - `session_start` / `session_destroy`

## Output

1. The corresponding `register*Advice(...)` registration code (placed before `app().run()`)
2. Intercepting-type annotation of the "exactly-once callback" discipline
3. SyncAdvice non-empty short-circuit example

## Example

```
/drogon-gen-advice advice_type=pre_routing_obs
```

## Reference file
For the detailed implementation guide see `references/code-guide.md` (signature table for the 11 advices, code templates, Forbidden Patterns). Read that file before generating code.
