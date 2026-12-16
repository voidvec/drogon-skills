---
name: drogon-gen-redis-config
description: Use when you need to configure a drogon Redis client or write execCommandAsync / subscription / coroutine calls; generates config.json fragments and runtime usage code.
license: MIT
---

# drogon-gen-redis-config

Generates Redis configuration (`config.json` fragments) for drogon projects.

## When to Use

Use this skill to quickly generate drogon-convention-compliant Redis configuration when you need to configure Redis connections.

## Input Parameters

- `name`: client name (default `default`)
- `host`: Redis host address (e.g. `127.0.0.1`)
- `port`: Redis port (default 6379)
- `username`: username (default empty; Redis 6.0+ ACL support)
- `passwd`: password (default empty)
- `db`: database number (default 0)
- `is_fast`: whether to use fast mode (default `false`)
- `connection_number`: connection count (default 1)
- `timeout`: timeout (default `-1.0`, meaning no timeout)

## Output

Generates a `config.json` fragment containing a correct `redis_clients` configuration.

## Example

```
/drogon-gen-redis-config host=127.0.0.1 port=6379 db=0
```

Generates a Redis configuration fragment.
## Reference Files
See `references/code-guide.md` for the detailed implementation guide (parameter validation, code templates, forbidden patterns). Read it before generating code.
