---
name: drogon-gen-db-config
description: Use when you need to configure drogon database connections (db_clients); generates PostgreSQL / MySQL / SQLite3 config.json fragments with key-name and SQL-injection discipline.
license: MIT
---

# drogon-gen-db-config

Generates database configuration (`config.json` fragments) for drogon projects.

## When to Use

Use this skill to quickly generate drogon-convention-compliant database configuration when you need to configure database connections.

## Input Parameters

- `db_type`: database type (`postgresql`, `mysql`, `sqlite3`)
- `name`: client name (default `default`)
- `host`: host address (PostgreSQL/MySQL)
- `port`: port (PostgreSQL/MySQL)
- `dbname`: database name (PostgreSQL/MySQL)
- `filename`: file path (SQLite)
- `user`: username (PostgreSQL/MySQL)
- `passwd`: password (PostgreSQL/MySQL)
- `connection_number`: connection count (**default 1**, not 10 — for N connections you must write it explicitly)

## Output

Generates a `config.json` fragment containing a correct `db_clients` configuration.

## Example

```
/drogon-gen-db-config db_type=postgresql host=localhost port=5432 dbname=mydb user=postgres
```

Generates a PostgreSQL configuration fragment.
## Reference Files
See `references/code-guide.md` for the detailed implementation guide (parameter validation, code templates, forbidden patterns). Read it before generating code.
