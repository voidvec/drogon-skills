---
name: drogon-gen-orm-model
description: Use when you need to generate drogon ORM model classes from database tables (drogon_ctl create model + model.json), configure relationship mappings, or wire generated models into CMake.
license: MIT
---

# drogon-gen-orm-model

Uses `drogon_ctl create model` to generate ORM model classes from an existing database (PostgreSQL / MySQL / SQLite3) and wire them into the build.

## When to Use

Use this skill when you need to generate ORM model classes from database tables (whole database or a single --table), configure foreign-key relationship mappings (auto detection + manual relationships), generate restful controller skeletons, or wire generated models into CMake (OBJECT library isolation + orm_compat.h compatibility shim). All command-line parameters and model.json fields follow the drogon v1.9.14 sources.

## Input Parameters

- `db_type`: `postgresql` / `mysql` / `sqlite3`
- `tables`: list of table names (optional; empty = all tables in the database)
- `connection info source`: the model.json configuration (host/port/dbname/user/passwd; sqlite3 uses filename) or supplied by the user
- `relationships`: whether to generate relationship mappings (optional; foreign-key auto detection + manual has one/has many/many to many, off by default)
- `restful`: whether to also generate restful controllers (optional, off by default)
- `output_dir`: model output directory (optional; defaults to the model.json directory, `-o` separates it)

## Output

1. A `<ClassName>.h/.cc` pair per table (`drogon_model::<dbname>` namespace, DO NOT EDIT)
2. The `model.json` generation configuration (commit it to version control)
3. A CMake integration snippet (OBJECT library isolation + orm_compat.h force-include)
4. `Mapper<T>` insert/query usage (callback-style)

## Example

```
/drogon-gen-orm-model db_type=postgresql tables=users,roles relationships=true
```

## Reference Files

See `references/code-guide.md` for the detailed implementation guide (parameter validation, per-parameter drogon_ctl reference, generated-artifact conventions, CMake integration, forbidden patterns). Read it before generating code.
