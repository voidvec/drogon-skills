---
name: drogon-gen-csp-view
description: Use when writing drogon CSP views (.csp: layout, embedded C++ logic, HttpViewData population) and the controller code that renders them; generates template code.
license: MIT
---

# drogon-gen-csp-view

Generate drogon CSP view templates (`.csp` files) and the matching controller rendering code.

## When to use

When an HTML page needs to be rendered, use this skill to quickly generate view templates that follow drogon CSP conventions.

## Input parameters

- `view_name`: View name (e.g. `UserList`)
- `layout`: Parent layout name (optional, e.g. `main`)
- `has_cpp_logic`: Whether C++ logic is needed (`true`/`false`, default `false`)
- `variables`: Template variable list (e.g. `name:string, age:int`)

## Output

1. The `.csp` template file (using the correct `@@`, `$$`, `[[ ]]`, `<%c++ %>` syntax)
2. The controller code snippet that renders the view
3. HttpViewData population code

## Example

```
/drogon-gen-csp-view view_name=UserList layout=main variables=title:string,users:vector
```

Generates a user list view template based on the main layout.

## Reference
See `references/code-guide.md` for the detailed implementation guide (parameter validation, code templates, forbidden patterns list). Read it before generating code.
