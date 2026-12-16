---
name: drogon-gen-orm-crud
description: Use when you need to write database query/insert/update/delete (CRUD/ORM) code; generates drogon-convention-compliant callback-style or coroutine-style implementations covering PostgreSQL / MySQL / SQLite3.
license: MIT
---

# drogon-gen-orm-crud

Generates drogon-convention-compliant ORM CRUD code, supporting both callback-style and coroutine-style.

## When to Use

Use this skill to quickly generate drogon-convention-compliant code when you need to write database query/insert/update/delete code.

## Input Parameters

- `db_type`: database type (`postgresql`, `mysql`, `sqlite3`)
- `table_name`: table name
- `operation_type`: operation type (`select`, `insert`, `update`, `delete`, `batch_insert`)
- `use_coroutine`: whether to use coroutines (`true`/`false`, default `true`)

## Output

1. Drogon-convention-compliant ORM CRUD code (callback-style or coroutine-style)
2. Explanations of:
   - How to obtain `Mapper<T>` or `CoroMapper<T>`
   - How to handle async callbacks or coroutines
   - How to handle errors (`DrogonDbException`)
   - How to handle transactions (if needed)

## Example

```
/drogon-gen-orm-crud db_type=postgresql table_name=users operation_type=select use_coroutine=true
```

Generates coroutine-style user query code.
## Reference Files
See `references/code-guide.md` for the detailed implementation guide (parameter validation, code templates, forbidden patterns). Read it before generating code.
