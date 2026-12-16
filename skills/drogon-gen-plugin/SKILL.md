---
name: drogon-gen-plugin
description: Use when you need an application-level lifecycle extension (connection pool, third-party SDK initialization, dedicated EventLoopThread, shutdown drain); generates the drogon Plugin class and config declaration.
license: MIT
---

# drogon-gen-plugin

Generates a drogon Plugin (system-level extension) class and its config declaration.

## When to use

Use this skill to generate drogon-convention-compliant Plugin code whenever a system-level extension (connection pool, third-party SDK initialization, global resource management) is needed. The plugin is initialized synchronously before `app().run()` and exists as a single instance for the whole application lifecycle.

**Difference from Filter / Middleware**: a Plugin does not handle requests; it handles application-level initialization and resource management. Filters do request interception; Middleware does the global processing chain. The three roles must not be mixed.

## Input parameters

- `plugin_name`: Plugin class name (required)
- `purpose`: description of the purpose (e.g. `redis_pool`, `sdk_init`)
- `config_keys`: configuration keys (read from the `plugins` array of `config.json`, format `key:type`)

## Output

1. Plugin class header file (inherits `drogon::Plugin<ClassName>`)
2. `initAndStart(const Json::Value &config)` / `shutdown()` implementation
3. Declaration snippet for the `plugins` array of `config.json`
4. Code for obtaining the plugin instance: `app().getPlugin<ClassName>()`

## Example

```
/drogon-gen-plugin plugin_name=RedisPool purpose=redis_pool config_keys=max_connections:int,timeout:double
```

Generates a Redis connection pool Plugin.

## Reference file

For the detailed implementation guide see `references/code-guide.md` (Plugin conventions, role-boundary comparison of the three mechanisms, Forbidden Patterns). Read that file before generating code.
