---
name: drogon-gen-filter
description: Use when you need a drogon request interceptor for auth, rate limiting, or input validation; generates the Filter class and registration code.
license: MIT
---

# drogon-gen-filter

Generates a drogon Filter (request interceptor) class and its registration code.

## When to use

Use this skill to generate drogon-convention-compliant Filter code whenever request interception (authentication, rate limiting, input validation) is needed.

## Input parameters

- `filter_name`: Filter class name
- `filter_type`: Filter type (`auth`, `rate_limit`, `input_validation`)
- `reject_status`: HTTP status code when rejected (default `401`)

## Output

1. Filter class header file (inherits `HttpFilter<ClassName, false>`)
2. `doFilter()` implementation (correct use of `fcb` + `fccb`)
3. `registerFilter()` registration code

## Example

```
/drogon-gen-filter filter_name=AuthFilter filter_type=auth
```

Generates an authentication interception Filter.

## Reference file
For the detailed implementation guide see `references/code-guide.md` (parameter validation, code templates, Forbidden Patterns). Read that file before generating code.
