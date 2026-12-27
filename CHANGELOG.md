# Changelog

All notable changes. Versions follow SemVer. Store changes always ship a migration.

## 0.1.0 (unreleased)

- `ck init`, `status`, `subs [--sync]`, `lb snap`, `lb history`, `submit`, `fill`, `check`, `log`, `export`, `demo`, `mcp`.
- Guarded submits: live limit re-check, `reserve`, idempotency keys, pre-submit file check, audit log, plan unless `--yes`.
- `--json` output (`"schema": "ck/1"`) and exit codes 0/1/2/3/4/5.
- MCP server (stdio) with `status`, `subs`, `lb_snap`, `lb_history`, `check_submission`, `fill_plan`, `submit`, `log`.
- SQLite store with numbered migrations.
