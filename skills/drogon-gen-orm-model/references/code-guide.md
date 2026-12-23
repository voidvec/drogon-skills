# drogon-gen-orm-model Implementation Guide

All command-line parameters and model.json fields were verified against the drogon v1.9.14 sources (`drogon_ctl/create_model.cc`, `drogon_ctl/create_model.h`, `drogon_ctl/templates/model_h.csp`).

## 1. Parameter Validation

Check each item before generating; stop and report at the first failure — never guess defaults:

- `db_type` can only be `postgresql` / `mysql` / `sqlite3` (`createModel` reads `rdbms` and dispatches after lowercasing at create_model.cc:1012-1016; when none of the three match it falls into the final else: create_model.cc:1369-1373 prints "Does not support <dbType>" and exit(1)).
- PG/MySQL: `dbname` and `user` are required; the tool exit(1)s when empty (create_model.cc:1063-1081); `host` defaults to `127.0.0.1`; **MySQL's `port` default is also 5432** (create_model.cc:1178) — MySQL must explicitly write `"port": 3306`.
- SQLite3: `filename` is required (create_model.cc:1287-1293).
- Both password keys `passwd` and `password` are accepted, with `passwd` taking precedence (create_model.cc:1082-1086).
- The database account needs table read permission: with insufficient PG privileges the tool prints "please check privileges on the table" per table (create_model.cc:293-296).
- `model.json` must exist inside the model directory; missing / unreadable / malformed JSON each report an error and exit (create_model.cc:1388-1427).

## 2. drogon_ctl create model Usage (source-verified)

Command form: `drogon_ctl create model [options] <model directory>...`, where `<model directory>` contains `model.json`.

### Command-line parameters (parsed by handleCommand at create_model.cc:1431-1500)

| Parameter | Purpose | Source location |
|------|------|----------|
| `--table=<table name>` | generate a model for only the specified single table | create_model.cc:1441-1447 |
| `-f` | force overwrite, skip the y/n interactive confirmation | create_model.cc:1449-1456 |
| `-o <dir>` / `--output <dir>` | separate the output directory from the directory holding model.json | create_model.cc:1457-1471 |
| `--clear-output` | delete all generated header/source files in the output directory before generating (implies -f; still one y/n confirmation) | create_model.cc:1473-1482, 1024-1055 |
| `--namespace <name>` | **(drogon >= v1.9.14)** override the generated `drogon_model::<name>` namespace (space-separated only; `--namespace=<name>` is **not** parsed; overrides `model.json` `"namespace"`) | create_model.cc:1485-1497 |
| `-se <ext>` / `-he <ext>` | **(drogon >= v1.9.14)** global `drogon_ctl` flags (`--source-ext`, `--header-ext`) to customize output extensions (default `cc`/`h`) | drogon_ctl/help.cc:29-35 |

**Contrary to common online claims (the sources are authoritative)**: parameters such as `-a`, `--conns`, `--r`, `--restful` **do not exist**, and connection strings cannot be passed on the command line. Whole-database generation, relationship mapping, and restful controllers are all driven by model.json configuration:

- **Whole-database generation**: with `"tables": []` (empty array or absent) all tables in the database are enumerated; filling in a table-name array generates only the specified tables, with names uniformly lowercased.
- **Relationship mapping (the real form of --r)**: the model.json `relationships` section; moreover drogon v1.9.14 **auto-detects foreign keys** — PG/MySQL/SQLite3 query information_schema / `PRAGMA foreign_key_list` respectively and automatically append bidirectional "has one" relationships (auto-disambiguating duplicate target tables via `target_table_alias` in v1.9.14), with explicitly configured user entries taking precedence.
- **Restful controllers (the real form of --restful)**: the model.json `restful_api_controllers` section with `enabled: true` (create_model.cc:1505-1682).

### Key model.json fields

Connection: `rdbms` / `host` / `port` / `dbname` / `user` / `passwd` (or `password`) / `client_encoding`; PG-only `schema` (defaults to `public`; when not public the generated code nests one extra same-named namespace, create_model.cc:280-283).

Relationship mapping (field validation at create_model.h:211-281; full boilerplate in templates/model_json.csp):

```json
"relationships": {
  "enabled": true,
  "items": [{
    "type": "has many",
    "original_table_name": "users",
    "original_key": "id",
    "target_table_name": "orders",
    "target_key": "user_id",
    "enable_reverse": true
  }]
}
```

`type` takes `has one` / `has many` / `many to many`; `many to many` also requires `pivot_table: {table_name, original_key, target_key}`; optional `original_table_alias` / `target_table_alias` rename the generated methods. Column value read/write conversion uses the `convert` section (`after_db_read` / `before_db_write` / `includes`, create_model.h:138-209).

Restful controller section: `enabled`, `resource_uri`, `class_name`, `filters` array, `db_client` (`name`/`is_fast`, must match the application config), `directory` (defaults to `controllers`), `generate_base_only` (when true only the `*Base` classes are generated, avoiding overwriting custom subclasses, create_model.cc:1629-1652).

⚠️ The **code defaults of both `resource_uri` and `class_name` are the string `"/*"`** (`create_model.cc:1520` and `:1528`), and every `*` is replaced with the **model class name** (`tableInfo["className"]`, `create_model.cc:1517`, the camelCase derived from the table name — not the table name itself):

| Key | Post-replacement processing | Default result for table `user_info` |
|----|-----------|------------------------|
| `resource_uri` | whole string `tolower` (`:1523-1526`) | `/userinfo` |
| `class_name` | not lowercased; `::` becomes `_` in the file name (`:1528-1533`) | class `UserInfo` (**same name as the model**, not `RestfulUserInfoCtrl`) |

The example `model.json` (`drogon_ctl/templates/model_json.csp:85-88`) explicitly writes `"resource_uri": "/*"` and `"class_name": "Restful*Ctrl"`, with a comment saying "by default" — that comment only explains the example values: omitting `class_name` falls back to `"/*"`, which yields a controller class named after the model. To get the `Restful*Ctrl` style you must write it out explicitly yourself; likewise the upstream comment "the asterisk stands for the table name" is inaccurate — the actual replacement source is the class name.

### Complete command example

PostgreSQL (authforge production mode, with model.json placed under src/models/):

```bash
mkdir -p src/models        # put the prepared model.json into this directory first
echo "y" | drogon_ctl create model src/models          # whole database (y answers the overwrite confirmation)
drogon_ctl create model --table=users src/models       # single table (confirmation still needs y, or add -f)
drogon_ctl create model -f -o build/gen src/models     # separate model.json from the output directory
```

MySQL: change model.json to `"rdbms": "mysql"` and **explicitly write `"port": 3306`**; the commands are identical. SQLite3: change to `"rdbms": "sqlite3"` + `"filename"`.

## 3. Generated Artifact Structure and Conventions

Each table generates `<ClassName>.h` + `<ClassName>.cc` (create_model.cc:530-536). The class name comes from the table name via underscore-to-camelCase conversion (`pay_order` → `PayOrder`, create_model.h:47-79). File headers carry `DO NOT EDIT. This file is generated by drogon_ctl` (templates/model_h.csp:7).

- Namespace `drogon_model::<dbname>` by default (customizable in drogon >= v1.9.14 via `model.json` `"namespace"` or `--namespace <name>`, with one extra nesting level for a PG non-public schema).
- Table metadata is **static members, not macros** — the `TABLE_NAME`/`primaryKey` macros often cited in older material do not exist in this version; per the sources: `Cols::_xxx` column-name constants, `tableName`, `primaryKeyNumber`, `primaryKeyName`, `PrimaryKeyType` (single primary key = column type; multiple primary keys = `std::tuple`, and sqlite3 multi-primary keys clear the auto-increment flag, create_model.cc:934-939).
- Each column generates `getValueOfXxx()` (returns a default value for NULL) / `getXxx()` (shared_ptr) / `setXxx()`, plus `toJson()`, `validateJsonForCreation/Update()`; relationship tables generate a synchronous `get<TargetClass>(clientPtr)` and a `(clientPtr, rcb, ecb)` callback version (model_h.csp:215-312).
- In-class friend declarations let `Mapper<T>` / `BaseBuilder` / `CoroMapper` access private members (model_h.csp:314-321). Type-mapping rules live inside the tool (PG `numeric`→`std::string`, `timestamp`→`trantor::Date`, `bytea`→`std::vector<char>`; MySQL `unsigned`→`u` prefix, `tinyint`→`int8_t`, create_model.cc:312-368, 627-691) — this is the fundamental reason they must be generated, never hand-written.
- **Customization discipline**: put business logic in a separate Repository/service layer (authforge's Postgres*Repository pattern) or wrapper classes; never touch the generated files. Re-run the generation command after table changes; the authforge flow is "backup to models_backup/ (gitignored) → regenerate → mv the headers into the include/ directory" (scripts/backend/generate-models.sh).

## 4. CMake Integration

**Pattern A: add_custom_command auto-generation** (frequently changing table schemas, CI able to reach the database). Use the generated files as OUTPUT, `-f` for non-interactive, and list model.json in DEPENDS:

```cmake
file(GLOB MODEL_SRCS ${CMAKE_CURRENT_SOURCE_DIR}/src/models/*.cc)
add_custom_command(OUTPUT ${MODEL_SRCS}
    COMMAND drogon_ctl create model -f ${CMAKE_CURRENT_SOURCE_DIR}/src/models
    DEPENDS ${CMAKE_CURRENT_SOURCE_DIR}/src/models/model.json)
```

**Pattern B (authforge / pay-plugin production mode): script-based manual generation + OBJECT library isolation**. Generated artifacts become their own target — they carry no first-party WERROR gate and stay out of coverage; warnings are suppressed per file instead of lowering the whole target's warning level (authforge uses `set_source_files_properties(... COMPILE_OPTIONS "/wd4100")`):

```cmake
add_library(xxx_models OBJECT src/models/A.cc src/models/B.cc)
target_include_directories(xxx_models PRIVATE src/models include)
target_link_libraries(xxx_models PRIVATE Drogon::Drogon)
target_sources(xxx PRIVATE $<TARGET_OBJECTS:xxx_models>)   # objects merged into the first-party library
```

**orm_compat.h codecvt shim (required for MSVC ≥ 19.43 / C++20)**: drogon internally relies on the deprecated `std::codecvt_utf8_utf16` for UTF-8 validation, and under C++20 with newer MSVC generated code raises compile warnings or even failures. The pay-plugin solution: `orm_compat.h` provides a minimal `codecvt_utf8_utf16` implementation inside `std` when `__cplusplus >= 202002L && !defined(_MSC_VER)`; on the MSVC side, `_SILENCE_CXX17_CODECVT_HEADER_DEPRECATION_WARNING` suppresses the deprecation warning. Force-include it into every translation unit that compiles generated code — **first-party targets that include generated headers need the same injection** (generated headers transitively expose the codecvt surface):

```cmake
if(MSVC)
    target_compile_options(xxx_models PRIVATE /FI"orm_compat.h" /utf-8)
    target_compile_definitions(xxx_models PRIVATE
        _SILENCE_CXX17_CODECVT_HEADER_DEPRECATION_WARNING _CRT_SECURE_NO_WARNINGS)
else()
    target_compile_options(xxx_models PRIVATE -include orm_compat.h)
    target_compile_definitions(xxx_models PRIVATE _SILENCE_CXX17_CODECVT_HEADER_DEPRECATION_WARNING)
endif()
# repeat the same /FI / -include block for the first-party target (its sources include generated headers)
```

## Forbidden Patterns

| Counter-example | Explanation |
|------|------|
| Hand-writing model classes instead of generating | Too many type-mapping branches (numeric→string, unsigned→u prefix, timestamp→Date); hand-writing is guaranteed to err; and without the friend Mapper declaration, Mapper<T> cannot access private members |
| Directly editing generated .h/.cc | The file header explicitly says DO NOT EDIT; regeneration overwrites outright and hand edits are lost (authforge CMake comment, verbatim: "regeneration would lose any hand-edit"); customization always goes through wrapper/Repository layers |
| Putting the generated directory under manual test coverage or a WERROR gate | pay-plugin: the model OBJECT library carries no WERROR gate and no gcov; authforge: suppress warnings per source file, never lower the whole target's warning level for this |
| Forgetting to add the model .cc files to CMake | Static constants like `Cols::_xxx` and the Mapper<T> explicit instantiations are all defined in the generated .cc; omitting them means undefined references |
| Custom restful subclasses without `generate_base_only` | Regeneration overwrites `*Base.h/.cc` and triggers overwrite confirmations for existing custom subclasses (create_model.cc:1629-1652); scripted runs can easily delete custom code by mistake |

## Mapper<T> Minimal Example (callback-style)

```cpp
#include <drogon/orm/Mapper.h>
using namespace drogon::orm;
using PayOrder = drogon_model::pay_test::PayOrder;

Mapper<PayOrder> mapper(app().getDbClient());            // construction: Mapper.h:124
mapper.insert(order,                                     // insert (Mapper.h:562, writes back the auto-increment primary key)
    [](PayOrder r) { LOG_INFO << "id=" << *r.getId(); },
    [](const DrogonDbException &e) { LOG_ERROR << e.base().what(); });
mapper.findOne(Criteria(PayOrder::Cols::_order_no,
                        CompareOperator::EQ, orderNo),   // query (Mapper.h:501)
    [](PayOrder r) { /* exactly one row hit */ },
    [](const DrogonDbException &e) { LOG_ERROR << e.base().what(); });
```

Callback types: `SingleRowCallback = std::function<void(T)>` (Mapper.h:254); `ExceptionCallback = std::function<void(const DrogonDbException &)>` (DbClient.h:42). When the row count is not exactly one, `findOne` goes to the exception callback (UnexpectedRows).
