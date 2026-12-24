# Release — drogon-skills

## What's new

This release upgrades the `drogon-skills` source-verified baseline from **drogon v1.9.13** to **drogon v1.9.14** and adds advisory hook rule **`CPP.011`**. See `CHANGELOG.md` `[0.9.0]` for full details.

- **Drogon v1.9.14 baseline & skills upgrade**: updated `docs/RULES.source.md`, all generated host artifacts (`CLAUDE.md`, `AGENTS.md`, `GEMINI.md`, `rules/AGENTS.md`, `.cursor-plugin/rules/drogon-plugin.mdc`), bilingual READMEs, `docs/SKILL-AUTHORING.md`, and affected skills against `drogon` `refs/tags/v1.9.14` (see `docs/UPGRADE-V1.9.14-DESIGN.md`).
  - `drogon-gen-websocket`: C++20 `WebSocketCoroController<T>` / `WS_CORO_PATH_*` guide & caveats (`try/catch`, per-connection concurrency interleaving, `AutoCreation=false` singleton dispatch) plus copy-on-write `PubSubService` callback-safe subscription notes.
  - `drogon-gen-db-config` & `drogon-gen-orm-crud`: `reconnect_interval`, SQLite `initialization_queries`, `app().hasDbClient` / `hasFastDbClient`, `SqlBinder::operator>>` compile-time check, `const std::string_view` binding, `Field::sqlType()`, and bounded PostgreSQL prepared-statement cache.
  - `drogon-gen-orm-model` & `drogon-create-controller`: `--namespace <name>` (space-separated) & `model.json` `"namespace"`, global `drogon_ctl` `-se`/`-he` flags, and HTTP `400` on invalid integer path parameters.
  - `drogon-gen-http-client`, `drogon-gen-cmake`, `drogon-gen-test`, `drogon-setup-config`, `drogon-gen-csp-view`: `HttpClient::addHeader` / `outstandingRequests`, `DROGON_USE_BOOST_UUID` & `jsoncpp_static`, `drogon_test` batch `-r <tests...>` & clean return, `bytesSize` `'6'` fix note, and re-anchored `file:line` citations.
- **New advisory hook rule `CPP.011` (`hooks/posttooluse.py`)**: warns on `co_await` inside callback-style `WebSocketController<T>` (suggesting `WebSocketCoroController<T>` or `// drogon-scan-ignore: CPP.011` for intentional `drogon::async_run` bridges; `warning` severity so Antigravity `PreToolUse` never hard-blocks valid code; ReDoS-bounded regex). Updated `CPP.003` (`WS_CORO_PATH_ADD`) and shifted citations in `CPP.007`/`CFG.001`/`CFG.002`.
- **Tests & fact guards**: added `CPP.011` positive/negative/ReDoS/Antigravity tests and 8 v1.9.14 positive canaries (`REQUIRED` 46 -> 54).

## Assets

### PyPI — `drogon-skills`

```bash
pipx install drogon-skills   # or pip install
drogon-skills install
```

Ships with bundled assets (22 skills + 2 hooks + CLAUDE.md).

### npm — `drogon-skills`

```bash
npx drogon-skills install
# or global: npm i -g drogon-skills && drogon-skills install
```

### Claude Code marketplace

```bash
claude plugin marketplace add https://github.com/voidvec/drogon-skills
claude plugin install drogon
```

## Checksums

- `dist/drogon_skills-*.whl` / `.tar.gz` (attached to this Release)
- npm tarball integrity hash available on npmjs.com
