---
name: drogon-setup-config
description: Use when writing or modifying a drogon project's config.json / config.yaml (listen address, HTTPS/SSL, static files, session, logging, custom_config); generates a complete configuration.
license: MIT
---

# drogon-setup-config

Generate the configuration file (`config.json` or `config.yaml`) for a drogon project.

## When to use

When creating a new drogon project or updating its configuration file, use this skill to quickly generate a config file that follows drogon conventions.

## Input parameters

- `format`: config file format (`json`/`yaml`, default `json`)
- `listen_address`: listen address (e.g. `0.0.0.0`, default `127.0.0.1`)
- `listen_port`: listen port (e.g. `8080`)
- `enable_https`: whether to enable SSL (`true`/`false`, default `false`)
- `enable_session`: whether to enable session (`true`/`false`; this skill defaults to `true`; drogon's own default is `false`, so the key must be written explicitly)
- `number_of_threads`: event loop thread count (`0` = CPU hardware concurrency)
- `log_level`: log level (only `TRACE`/`DEBUG`/`INFO`/`WARN` are accepted; this skill defaults to `INFO`, while **drogon's own default `DEBUG`** is the framework behavior, `ConfigLoader.cc:168`. `ERROR`/`FATAL` are not valid values: they are written without any error and just silently ignored)

## Output

Generates a `config.json` or `config.yaml` file.

## Example

```
/drogon-setup-config listen_port=8080 enable_session=true log_level=DEBUG
```

Generates `config.json` containing listen address, port, session, logging and other settings.
## Reference
See `references/code-guide.md` for the detailed implementation guide (parameter validation, code templates, forbidden patterns list). Read it before generating code.
