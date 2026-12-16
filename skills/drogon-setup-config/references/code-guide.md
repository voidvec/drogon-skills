# drogon-setup-config Implementation

## Input parsing

Extract from user input:
- `format`: config file format (default `json`)
- `listen_address`: listen address (default `127.0.0.1`)
- `listen_port`: listen port (required)
- `enable_https`: whether to enable SSL (default `false`)
- `enable_session`: whether to enable session (default `true`; **drogon's own default is `false`**, `ConfigLoader.cc:266` — for the "generate a web service" scenario this skill raises it to `true`, and the key must be written explicitly on generation)
- `number_of_threads`: event loop thread count (default `0`; on the drogon side the key priority is `threads_num` → default 1, and `number_of_threads` is only read when `threads_num` is 1, `ConfigLoader.cc:251-255`)
- `log_level`: log level (this skill defaults to `INFO`; **drogon only accepts `TRACE`/`DEBUG`/`INFO`/`WARN`**, the source default is `DEBUG`, `ConfigLoader.cc:168-184` — writing `ERROR`/`FATAL` raises no error but `setLogLevel` is **never** called, so the level stays at trantor's built-in default)

## JSON template

```json
{
  "listeners": [
    {
      "address": "${listen_address}",
      "port": ${listen_port},
      "https": ${enable_https}
    }
  ],
  "app": {
    "number_of_threads": ${number_of_threads},
    "enable_session": ${enable_session},
    "session_timeout": 1200,
    "log": {
      "log_path": "./logs",
      "log_size_limit": 104857600,
      "max_files": 0,
      "log_level": "${log_level}"
    }
  }
}
```

## YAML template

```yaml
listeners:
  - address: ${listen_address}
    port: ${listen_port}
    https: ${enable_https}
app:
  number_of_threads: ${number_of_threads}
  enable_session: ${enable_session}
  session_timeout: 1200
  log:
    log_path: ./logs
    log_size_limit: 104857600
    max_files: 0
    log_level: ${log_level}
```

## File generation

1. Pick the template by `format` (JSON or YAML)
2. Substitute the template variables with actual values
3. Generate the `config.json` or `config.yaml` file into the project root

## Config loading semantics and discipline

### Path resolution (`app().loadConfigFile`)
1. Relative paths: resolved against the current working directory (CWD)
2. Absolute paths: used as-is
3. Path separators: drogon internally normalizes them via `drogon::utils::toNativePath()` to the platform-native form (`\` on Windows, `/` on Unix)

### Load failure handling (source `lib/src/ConfigLoader.cc`)
- Missing file / no permission / parse failure all throw `std::runtime_error`.
- You **must** wrap `loadConfigFile()` in try/catch; **never** assume the config loads successfully.

### Format discipline
- The format is auto-detected from the extension (`.json` / `.yaml` / `.yml`).
- **Never** use JSON syntax in YAML (double-quoted keys), and **never** use YAML syntax in JSON (unquoted keys, comments).

### Multi-environment configuration
Prefer environment-variable overrides (`setenv()` before `loadConfigFile`) or multiple files (`config.dev.json` / `config.prod.json`) selected in `main`. **Never** suggest hand-editing configs (version-control risk), and **never** hardcode environment-specific settings (IPs, ports).

## Config key semantics (frequent pitfalls)

- `listeners[].https` must be a **boolean** `true/false` (not a string); an HTTPS listener also requires `cert` / `key` (`ConfigLoader.cc:652-653`). There is also a top-level global `ssl` block (`ConfigLoader.cc:705`).
- `client_max_body_size`: request body size limit; the value is a **string** such as `"1M"`/`"20M"` (`ConfigLoader.cc:467`); it must be raised for file-upload scenarios; the equivalent code API is `app().setClientMaxBodySize(bytes)`.
  - ⚠️ This value is parsed by `bytesSize()` (`ConfigLoader.cc:43-106`): a trailing `K/M/G/T` (either case) converts to bytes, a trailing digit is accepted as plain bytes — **but the digit whitelist is missing `'6'`** (`:78-86` lists `0-5` and `7-9` individually, omitting `6`). So a pure-digit value ending in 6 (e.g. `"1048576"` = 1M) hits `return false` and throws `std::runtime_error("Error format of client_max_body_size")`, failing config loading outright; a JSON number `1048576` fails the same way (jsoncpp's `asString()` turns the int into a decimal string, not an empty one). **Always generate the value with a `K`/`M`/`G` suffix** (`"1M"` instead of `"1048576"`) to sidestep this upstream defect.
  - Only an **empty string** (i.e. JSON `null`, whose `asString()` returns `""`) means unlimited (`:45-48` sets `size` to `size_t(-1)`); do not expect "a numeric type to automatically mean unlimited".
- The connection-count keys are `max_connections` / `max_connections_per_ip` (**not** `max_connection_num`).
- **Never** emit wrong key names: `threads`, `num_threads`, `enable_sessions` (the correct one is `enable_session`), `max_connection_num`.
- **Never** write booleans as strings.

## HTTPS listener full fields (verified against source, v1.9.13)

All fields of each object in the `listeners[]` array (source `ConfigLoader.cc:642-674` `loadListeners`, ground truth `config.example.json:15-38`):

| Field | Type | Default | Source | Meaning |
|------|------|--------|------|------|
| `address` | string | `"0.0.0.0"` | `ConfigLoader.cc:649` | listen IP |
| `port` | integer | `0` | `ConfigLoader.cc:650` | listen port |
| `https` | **boolean** | `false` | `ConfigLoader.cc:651` | whether to enable TLS |
| `cert` | string | `""` | `ConfigLoader.cc:652` | certificate path; **when empty, falls back to the global `ssl` block** |
| `key` | string | `""` | `ConfigLoader.cc:653` | private key path; falls back to the global `ssl` block when empty |
| `use_old_tls` | boolean | `false` | `ConfigLoader.cc:654` | allow TLS1.0/1.1 |
| `ssl_conf` | array | none | `ConfigLoader.cc:656-669` | 1- or 2-element tuples, passed to `SSL_CONF_cmd` |

Top-level global `ssl` block (source `ConfigLoader.cc:676-699` `loadSSL`, `config.example.json:5-14`):
- `cert` (`:681`), `key` (`:680`): global certificate/private key, used by HTTPS listeners whose `cert`/`key` are empty
- `conf`: array of 1-2 element tuples (e.g. `["Options", "-SessionTicket"]`)

Full example (HTTP + HTTPS dual listeners):

```json
{
    "ssl": {
        "cert": "certs/server.crt",
        "key": "certs/server.key"
    },
    "listeners": [
        { "address": "0.0.0.0", "port": 80, "https": false },
        {
            "address": "0.0.0.0",
            "port": 443,
            "https": true,
            "cert": "",
            "key": "",
            "use_old_tls": false,
            "ssl_conf": [ ["MinProtocol", "TLSv1.2"] ]
        }
    ]
}
```

Discipline:
- `ssl_conf` / `conf` elements must be 1- or 2-element arrays, otherwise `LOG_FATAL` + `abort` (`ConfigLoader.cc:660-665`).
- **Never** write only `"https": true` without any certificate (listener-level or global, one of the two); startup errors out.
- Equivalent code API: `app().addListener(addr, port, useSSL, cert, key, useOldTLS, sslConfCmds)` (the call form at `ConfigLoader.cc:671-672`).

## Static file serving configuration (verified against source, v1.9.13)

Everything lives in the `app` section (source `ConfigLoader.cc:246-530` `loadApp`, field names per `config.example.json:116-187`):

| Field | Type | Default | Source | Meaning |
|------|------|--------|------|------|
| `document_root` | string | `"./"` | `ConfigLoader.cc:281-284` | static files root directory |
| `home_page` | string | `"index.html"` | `ConfigLoader.cc:499` | home page file served for `/` |
| `use_implicit_page` | boolean | `true` | `ConfigLoader.cc:500-501` | implicitly serve the implicit page on directory access |
| `implicit_page` | string | `"index.html"` | `ConfigLoader.cc:502-503` | implicit page file name |
| `upload_path` | string | `"uploads"` | `ConfigLoader.cc:306-307` | upload save directory (relative to `document_root`) |
| `static_file_headers` | array | none | `ConfigLoader.cc:286-304` | extra response headers for static files |
| `static_files_cache_time` | integer | `5` | `ConfigLoader.cc:446-447` | cache seconds: `0` = cache forever, **negative = no caching** |
| `file_types` | array | built-in list | `ConfigLoader.cc:309-319` | extensions allowed for download |
| `mime` | object | none | `ConfigLoader.cc:504-523` | extension → extra MIME mapping |
| `locations` | array | none | `ConfigLoader.cc:321-373` | static file locations by URI prefix |
| `gzip_static` | boolean | `true` | `ConfigLoader.cc:463-464` | prefer serving the matching `.gz` file |
| `br_static` | boolean | `true` | `ConfigLoader.cc:465-466` | prefer serving the matching `.br` file |
| `use_sendfile` | boolean | `true` | `ConfigLoader.cc:440-441` | send static files with `sendfile()` |

**Note**: **`enable_static_file_cache` is not a real field** — the key exists neither in `config.example.json` nor in `ConfigLoader.cc`; the cache switch is controlled by the value of `static_files_cache_time` (`0` forever / negative disables). **Never** generate that key name.

Full `static_file_headers` example (must be an array of `name`/`value` objects, otherwise throws `std::runtime_error`, `ConfigLoader.cc:299-303`):

```json
"app": {
    "document_root": "./public",
    "upload_path": "uploads",
    "static_files_cache_time": 3600,
    "static_file_headers": [
        { "name": "Cache-Control", "value": "public, max-age=3600" },
        { "name": "X-Content-Type-Options", "value": "nosniff" }
    ]
}
```

## custom_config and getCustomConfig

The top-level `custom_config` section of `config.json` (`config.example.json:348-358`) is reserved for application-specific configuration; ConfigLoader does not parse its contents, and the app reads it via `app().getCustomConfig()` — implemented as `jsonConfig_["custom_config"]` (`HttpAppFrameworkImpl.h:56`).

How to write it in config.json:

```json
{
    "custom_config": {
        "pay": {
            "base_path": "/api/pay",
            "metrics_base_url": "http://127.0.0.1:5566/metrics/base"
        },
        "credentials": [
            { "user": "drogon", "password": "dr0g0n" }
        ]
    }
}
```

Full read pattern (jsoncpp iteration + type assertions):

```cpp
const Json::Value &custom = app().getCustomConfig();

// 1. Scalar read: get(key, default) provides a fallback; never use bare asString() (a missing key yields jsoncpp's default-constructed value)
std::string basePath = custom["pay"].get("base_path", "/api/pay").asString();

// 2. Existence + type guard before reading (the whole section may be missing)
if (custom.isMember("pay") && custom["pay"].isObject())
{
    const Json::Value &pay = custom["pay"];
    if (pay.isMember("metrics_base_url"))
        url = pay["metrics_base_url"].asString();
}

// 3. Iterate object keys (getMemberNames returns vector<string>)
for (const auto &key : custom.getMemberNames())
{
    LOG_DEBUG << "custom_config key: " << key;
}

// 4. Iterate an array + type assertion
for (const auto &cred : custom["credentials"])
{
    if (cred.isObject())
        LOG_DEBUG << "user=" << cred.get("user", "").asString();
}
```

Discipline:
- `getCustomConfig()` returns `const Json::Value&` (a reference into the singleton's JSON); **never** hold it long-term and mutate it across threads.
- **Never** write sensitive values (passwords, keys) in plaintext into `custom_config` committed to version control — use placeholders + runtime environment-variable substitution (see next section).

## loadConfigJson programmatic loading (.env / placeholder replacement pattern)

`app().loadConfigJson(const Json::Value &)` / `loadConfigJson(Json::Value &&)` (`HttpAppFramework.h:469`/`:479`) accept a JSON object shaped like a config file; both are `noexcept(false)` — **they throw too, so try/catch is mandatory**.

The pattern below (from pay-plugin; it is a private repository, and drogon v1.9.13 has **no** `pay-server` directory under `examples/`, so no line-number coordinates are given — only the minimal self-evident sample below): first load `.env` into the environment, then read `config.json`, replace the `__env_var:VAR__` placeholders, and finally `loadConfigJson(std::move(json))`:

```cpp
#include <drogon/drogon.h>
#include <json/json.h>
#include <fstream>

int main()
{
    // 1. Load .env into the process environment (setenv line by line, KEY=VALUE)
    ConfigLoader::loadEnvFile(".env");

    // 2. Parse config.json manually (jsoncpp; do not use the deprecated Json::Reader)
    std::ifstream configFile("./config.json");
    if (!configFile.is_open())
    {
        LOG_FATAL << "Failed to open config.json";
        return 1;
    }
    Json::Value config;
    Json::CharReaderBuilder builder;
    std::string errors;
    if (!Json::parseFromStream(builder, configFile, &config, &errors))
    {
        LOG_FATAL << "Failed to parse config.json: " << errors;
        return 1;
    }

    // 3. Replace placeholders recursively:
    //    "__env_var:PAY_DB_PASSWORD__" -> getenv("PAY_DB_PASSWORD")
    //    "__env_var__"                  -> use the key name as the environment variable name
    Json::Value processedConfig = ConfigLoader::loadConfig(config);

    // 4. Hand over to the framework (rvalue overload, avoids copying the whole JSON tree)
    drogon::app().loadConfigJson(std::move(processedConfig));
    drogon::app().run();
}
```

Placeholder notation in config.json:

```json
"db_clients": [
    {
        "name": "default",
        "rdbms": "postgresql",
        "host": "127.0.0.1",
        "dbname": "pay_db",
        "user": "pay",
        "passwd": "__env_var:PAY_DB_PASSWORD__"
    }
]
```

Discipline:
- **Always** call `loadConfigJson` before `app().run()` (same timing as `loadConfigFile`).
- Use `loadConfigJson` or `loadConfigFile`, never both in sequence (**never** call both — the later call overwrites part of the earlier state with unpredictable behavior).
- **Never** commit plaintext passwords in config.json to version control — .env stays out of the repo (injected via environment variables in CI).

## Multi-environment configuration practice (authforge pattern)

A multi-environment layout proven in authforge (`apps/server/config/`), the full practice on top of the "multi-environment configuration" section above:

```
apps/server/config/
├── config.json        # development baseline (parts common to all environments)
├── config.dev.json    # local development (localhost DB/Redis, permissive CORS)
├── config.ci.json     # CI (in-memory storage, persistence disabled)
├── config.bench.json  # load testing (high concurrency, tuned connection pool)
└── config.prod.json   # production (all security features enabled, HTTPS, strict CORS)
```

- **Loading**: chosen at deploy time, no runtime if/else — the Dockerfile does `COPY config.prod.json ./config.json`, and the program only ever looks for `./config.json`; `main` only does candidate-path fallback (`./config.json` → `../config.json`).
- **Sensitive values**: prod configs carry placeholder sentinels (e.g. `"passwd": "OVERRIDE_VIA_FULLA_DB_PASSWORD"`), overridden at runtime by environment variables (`FULLA_DB_PASSWORD` etc.); **never** leave real credentials in prod JSON.
- **Example environment diff** (dev → prod): DB host `127.0.0.1` → `postgres`; `number_of_threads` `1` → `0` (CPU core count); `session_same_site` `"Null"` → `"Lax"`; `number_of_connections`, `timeout`, `auto_batch`, `statement_timeout` all raised per environment.
- **Sync discipline**: when changing the `config.json` baseline you **must** propagate to `config.dev.json` / `config.ci.json` / `config.prod.json` (otherwise environments drift; mandated verbatim in authforge's AGENTS.md).
- **Never** debug locally against `config.prod.json` (prod enables Hodor rate limiting / strict CORS, so local behavior diverges).

## Forbidden Patterns

- **Never** leave real credentials in prod configs; write placeholder sentinels overridden by environment variables at runtime.
- **Never** use **nonexistent** key names (e.g. `enable_static_file_cache`) — no such setting exists in the v1.9.13 source.
- **Never** write `ssl` as the string `"true"` — it must be boolean `true`.
- **Never** use `config.prod.json` for local development debugging (rate limiting and strict CORS make behavior differ from local).
- **Never** switch environments with runtime if/else — pick the file at deploy time (Dockerfile `COPY`), and the program only reads `./config.json`.
- **Never** change the `config.json` baseline without syncing the diff to `config.dev.json` / `config.ci.json` / `config.prod.json` (environment drift).
- **Never** write a TLS listener with only `port` and omit `cert` / `key` — an HTTPS listener must be configured as a pair.

## Error handling

The following is **this skill's** validation of its input parameters (`format` / `listen_port` / `log_level` are skill parameters, not drogon key names):

- `format` is not `json` or `yaml`: return an error message
- `listen_port` is not a valid port number: return an error message
- `log_level` is not a valid log level: return an error message
- File write fails: return an error message

drogon itself does **not** do this validation for you: `ConfigLoader.cc:168` reads `log_level` (source default `DEBUG`), and `:169-184` only matches the four strings `TRACE`/`DEBUG`/`INFO`/`WARN` — there is no `else` branch and no `ERROR`/`FATAL` branch. When you write `ERROR`, `setLogLevel` is never called at all, the level stays at trantor's built-in default, and no error is reported. So invalid values must be rejected at config-generation time.
