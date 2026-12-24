# drogon-gen-db-config Implementation

## Input Parsing

Extract from user input:
- `db_type`: database type (required)
- `name`: client name (default `default`)
- `host`: host address (PostgreSQL/MySQL)
- `port`: port (PostgreSQL/MySQL)
- `dbname`: database name (PostgreSQL/MySQL)
- `filename`: file path (SQLite)
- `user`: username (PostgreSQL/MySQL)
- `passwd`: password (PostgreSQL/MySQL)
- `connection_number`: connection count (**default 1**, `ConfigLoader.cc:558`; the alias `number_of_connections` is only read when the parsed `connection_number` is exactly 1, `:559-562`)
- `reconnect_interval` (drogon >= v1.9.14, PG/MySQL): seconds before recreating a lost DB connection (**default `1.0`**, `ConfigLoader.cc:573-574`; programmatic `DbClient::setReconnectInterval(double)` at `DbClient.h:367`)
- `initialization_queries` (drogon >= v1.9.14, SQLite3 only): JSON array of SQL strings executed sequentially on every pool connection during `init()` (`ConfigLoader.cc:586-604`, `DbClient::newSqlite3Client(connInfo, connNum, initializationQueries)` at `DbClient.h:145`)

## Configuration Templates

**postgresql**:
```json
{
  "name": "${name}",
  "rdbms": "postgresql",
  "host": "${host}",
  "port": ${port},
  "dbname": "${dbname}",
  "user": "${user}",
  "passwd": "${passwd}",
  "is_fast": false,
  "connection_number": ${connection_number}
}
```

**mysql**:
```json
{
  "name": "${name}",
  "rdbms": "mysql",
  "host": "${host}",
  "port": ${port},
  "dbname": "${dbname}",
  "user": "${user}",
  "passwd": "${passwd}",
  "is_fast": false,
  "connection_number": ${connection_number}
}
```

**sqlite3**:
```json
{
  "name": "${name}",
  "rdbms": "sqlite3",
  "filename": "${filename}",
  "is_fast": false,
  "connection_number": 1,
  "initialization_queries": ["PRAGMA journal_mode=WAL;", "PRAGMA foreign_keys=ON;"]
}
```

## File Generation

1. Select the matching configuration template according to `db_type`
2. Replace the template variables with the actual values
3. Generate the `db_clients` fragment (the user must manually embed it into `config.json`)

## Key-Name Discipline (High-Frequency Pitfalls)

- There are only two wrong key names: `db_name` (correct `dbname`) and `username` (correct `user`; `username` is a **redis_clients** section key, `ConfigLoader.cc:634`, and has no effect inside the db section).
- `password` is **not** a wrong key: the source reads `passwd` first and falls back to `password` when it is empty (`ConfigLoader.cc:553-557`), so it is a **legitimate fallback key**, just not the first choice. Always generate `passwd`; if the user already has `password`, do not "fix" it as if it were wrong.
- `port` / `connection_number` must be integers (written as strings, `asUInt()` reads nothing).
- SQLite uses `filename`; `connection_number` greater than 1 is a **legal** configuration (`DbClientImpl.cc:97-106` creates N connections); only SQLite's loop count gets pinned to 1 (`:62-67`) and accesses are serialized by a `SharedMutex`, so the concurrency benefit is limited — never describe it as "restricted to 1".
- `host` / `port` / `is_fast` inside the SQLite section are **silently discarded**: `Sqlite3Config` (`DbConfig.h:56-63`) takes only `connectionNumber`, `filename`, `name`, `timeout`, and (v1.9.14+) `initializationQueries`; configuring the others neither errors nor takes effect.
- **SQLite `initialization_queries` caveats (v1.9.14+)**: non-array or non-string entries throw `std::runtime_error` at config load (`ConfigLoader.cc:590-601`); non-`sqlite3` clients silently ignore this key; at runtime, queries run sequentially via `sqlite3_exec()` in `Sqlite3Connection::init()` and the first non-`SQLITE_OK` error aborts initialization and closes the connection.
- **Checking client existence at runtime (v1.9.14+)**: use `app().hasDbClient(name)` / `app().hasFastDbClient(name)` (`HttpAppFramework.h:1408, 1416`). Both **must be called after `app().run()`** (they return `false` before `run()` starts), and a client with `is_fast: true` returns `true` only for `hasFastDbClient()`, not `hasDbClient()`.
- Key names and values must strictly match the templates above.

## Runtime Error-Handling Discipline

Database-related runtime rules (remind the user of these when generating configuration):

- **`loadConfigFile` failure**: the thrown `std::runtime_error` values are all **configuration-file-level** errors — `:113` file missing, `:117` no read permission, `:124` file name without extension, `:139` JSON/YAML parse failure, `:301` `static_file_headers` not an array; the only database-related one is `:545-549` (empty `dbname` for PG/MySQL). **Database connection failures do not throw here**: SQLite open failure only does `LOG_FATAL` + the failure callback (`orm_lib/src/sqlite3_impl/Sqlite3Connection.cc:120-131`), and PG/MySQL connection failures surface at runtime as `DrogonDbException` / failure callbacks. `loadConfigFile()` still **must** be wrapped in try/catch, but do not mistake it for protection against connection failures — it has no jurisdiction over connections.
- **Runtime `DrogonDbException`** (e.g. a unique-key conflict): invoke `callback` with an error response in the async Mapper's failure callback and log via `LOG_ERROR`; **Forbidden**: ignoring the exception; **Forbidden**: writing only the success callback and forgetting the failure callback.
- **SQL injection protection**: the `Mapper<T>` methods (`findBy` / `findOne` / `deleteBy` / `updateBy`) are automatically parameterized through `Criteria`. **Forbidden**: hand-concatenating SQL strings; when hand-written SQL is unavoidable, use `$1`/`$2` placeholders + parameter passing.

## Forbidden Patterns

- **Forbidden**: writing `db_name` / `username` in the db section (should be `dbname` / `user`); `password` is not on the forbidden list — it is the legitimate fallback key when `passwd` is empty.
- **Forbidden**: writing `port` / `connection_number` as strings — they must be integers.
- **Forbidden**: writing SQLite as if it needed `host` / `port`: use only `filename`; extra `host`/`port`/`is_fast` entries are silently discarded. `connection_number` may be greater than 1 (legal, just with limited concurrency benefit); **Forbidden**: describing it as "restricted to 1" or treating larger values as invalid configuration.
- **Forbidden**: omitting try/catch around `loadConfigFile()` — but it only guards configuration-file-level errors, not database connectivity failures (those surface at runtime as `DrogonDbException` / failure callbacks).
- **Forbidden**: hand-concatenating SQL strings (SQL injection); when hand-written SQL is unavoidable, use `$1` / `$2` placeholders + parameter binding.
- **Forbidden**: implementing only the success callback while omitting the failure callback — `DrogonDbException` would be silently swallowed.

## Error Handling

- Invalid `db_type`: return an error message
- `host`/`port` used in a SQLite configuration: return an error message
- Missing required fields in a PostgreSQL/MySQL configuration: return an error message
