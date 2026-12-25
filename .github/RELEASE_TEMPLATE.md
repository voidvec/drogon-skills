# Release — drogon-skills

## What's new

Patch release following `v0.9.0` with Drogon v1.9.14 skill audit fixes, additional API documentation, and CI/publishing updates. See `CHANGELOG.md` `[0.9.1]` for full details.

- **Drogon v1.9.14 skill audit fixes (#30)**:
  - `drogon-gen-orm-crud` & `docs/UPGRADE-V1.9.14-DESIGN.md`: corrected `SqlFieldType` → `SqlType` & `ColumnMeta`, and documented full `Field` column metadata accessors (`sqlType`, `nativeTypeName`, `columnLength`, `precision`, `scale`, `isNullable`, `isUnsigned`).
  - `drogon-gen-orm-crud`, `drogon-gen-coroutine-handler`, `drogon-gen-http-client`: fixed `Task<HttpResponsePtr>` handler template signature (pass `req` by value, remove `callback`) and changed exception-path responses from default `200 OK` to `k500InternalServerError` / `k502BadGateway`.
  - `drogon-gen-plugin`: unified `initAndStart()` timing description (`inside app().run()`) and fixed `app().getPlugin<T>()()` → `app().getPlugin<T>()` (plus `getSharedPlugin<T>()` note).
- **Additional source-verified APIs (#30)**: `TransactionType` (`Deferred`/`Immediate`/`Exclusive`), `execSqlCoro(sql, vector<T>)`, `RawParameter`, `when_all`, `queueInLoopCoro`, `drogon::Mutex`, memory-buffer `UploadFile`, and `HttpResponse::setCloseConnection` / `setAllowCompression`.
- **CI & publishing (#29)**: switched macOS runner to `macos-15-intel`, bumped GitHub Actions to Node 24, and prepared OIDC trusted publishing.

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
