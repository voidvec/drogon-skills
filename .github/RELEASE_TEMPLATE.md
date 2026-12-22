# Release — drogon-skills

## What's new

This release introduces **Phase 1 deterministic false-positive governance** for the Drogon API scanner (`drogon-skills scan` and editor hooks) with zero probabilistic suppression — all existing rule regexes and severities remain unchanged. See `CHANGELOG.md` `[0.8.1]` for full details.

- **L0 static directory pruning**: automatically skips dot-directories (`.worktrees`, `.github`, `.idea`, etc.), `worktrees`, `vendor`, `third_party`, `3rdparty`, `venv`, and `cmake-build-*` at any depth, plus root-level `dist`/`out`/`target` only (protecting deep source dirs like `src/target/`). Explicit file/directory arguments are never pruned.
- **Deterministic `TEST.002` GTest gate**: skips `ASSERT_*` warnings only when a line-anchored `#include <gtest/...>` or `gmock/...` directive is present (including full-disk evaluation in hook mode).
- **Declarative exemptions with visible counts**:
  - `.drogonscan.json` supports top-level `exclude` (whole-file skip) and `rules.<ID>.exclude` (rule-only skip, leaving all other rules active on the file), fail-closed in scan mode (`exit 2`) and fail-safe in hook mode.
  - Inline markers `drogon-scan-ignore: <RULE_ID>` and `drogon-scan-ignore-next-line: <RULE_ID>` (with optional trailing reason, no bare markers or wildcards), filtered per-match via `re.finditer` so an ignored match never hides a later true violation.
- **Line numbers & visibility counters**: human output shows `line N` and footer suppression/exclusion totals; JSON output adds backward-compatible `findings[].rules[].line`, `suppressed`, `excluded_files`, and `rule_exclusions`.
- **Antigravity PreToolUse sync**: `scripts/antigravity-hook.py` now shares the same `scan_hook_snippet` engine entry point.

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
