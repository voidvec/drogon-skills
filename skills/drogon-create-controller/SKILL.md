---
name: drogon-create-controller
description: Use when you need to create drogon controllers for routes / endpoints; generates .h + .cc (HttpSimpleController / HttpController / WebSocketController), covering path prefix, `{N}` path parameter and auto-registration discipline.
license: MIT
---

# drogon-create-controller

Generates drogon controller code (`.h` + `.cc`) supporting the three types `HttpSimpleController`, `HttpController`, and `WebSocketController`.

## When to use

Use this skill when you need to create a new drogon controller and quickly generate code files that follow drogon conventions.

## Input parameters

- `controller_type`: controller type (`simple`, `http`, `restful`, `websocket`)
- `class_name`: controller class name (PascalCase)
- `namespace`: namespace (optional, e.g. `myapp`). `drogon_ctl create controller` has **no** `--namespace` option; any extra argument starting with `-` makes the command report an argument error directly and generate **no files** (the argument whitelist in source `create_controller.cc:26-57`); the namespace can only be merged into the class name as `myapp::MyCtrl` (a `::` prefix generates a real nested `namespace`, source `create_controller.cc:104-116`)
- `resource`: resource name (optional, only valid when `controller_type=restful`)

## Output

1. Runs the `drogon_ctl create controller` command
2. Generates the controller code files — the file name replaces `::` with `_` in the class name and is written to the **current working directory** (`myapp::MyCtrl` → `myapp_MyCtrl.h` / `myapp_MyCtrl.cc`), with **no `controllers/` subdirectory** (source `create_controller.cc:350-355`)
3. Explains the location of the generated files and how to use them

## Example

```
/drogon-create-controller controller_type=simple class_name=myapp::MyCtrl
```

Generated files:
- `myapp_MyCtrl.h`
- `myapp_MyCtrl.cc`
## Reference
See `references/code-guide.md` for the detailed implementation guide (input validation, code templates, Forbidden Patterns). Read it before generating code.
