---
name: drogon-gen-cmake
description: Use when writing CMakeLists.txt for a drogon project (ORM / Redis / coroutines / CSP views, Conan 2 or MSVC specifics); generates build scripts.
license: MIT
---

# drogon-gen-cmake

Generate the `CMakeLists.txt` for a drogon project, supporting ORM, Redis, WebSocket, C++20, coroutines and other features.

## When to use

When creating a new drogon project or updating its CMake configuration, use this skill to quickly generate a CMakeLists.txt that follows drogon conventions.

## Input parameters

- `project_name`: project name (e.g. `myapp`)
- `enable_orm`: whether to enable ORM (`true`/`false`, default `false`)
- `enable_redis`: whether to enable Redis (`true`/`false`, default `false`)
- `enable_websocket`: whether to enable WebSocket (`true`/`false`, default `false`)
- `cxx_standard`: C++ standard (`17`/`20`, default `20`)
- `use_coroutine`: whether to enable coroutines (`true`/`false`, default `false`)

## Output

Generates a `CMakeLists.txt` file containing the full drogon project configuration.

## Example

```
/drogon-gen-cmake project_name=myapp enable_orm=true cxx_standard=20 use_coroutine=true
```

Generates `CMakeLists.txt` containing:
- `find_package(Drogon CONFIG REQUIRED)`
- `target_link_libraries(your_app PRIVATE Drogon::Drogon)` (ORM / Redis / WebSocket all live in this one target; there are no separate library targets)
- `set(CMAKE_CXX_STANDARD 20)` + `CMAKE_CXX_STANDARD_REQUIRED ON` (coroutines are decided by drogon's **own** `USE_COROUTINE` switch; **do not** write `target_compile_definitions(... USE_COROUTINE)` downstream — it has no effect on the already-installed `Drogon::Drogon`)
## Reference
See `references/code-guide.md` for the detailed implementation guide (parameter validation, code templates, forbidden patterns list). Read it before generating code.
