# AGENTS.md

compkeeper (`ck`) is a small Python CLI and library for running a Kaggle competition safely. Independent tool; works with Kaggle.

## For agents using ck
- Start with `ck status --json`. It gives slots left, the reset time, pending scores and quota in one object.
- Check a file first: `ck check preds.csv --json`.
- Plan, then send: `ck submit preds.csv -m "what this is" --by <your-name>` shows a plan; add `--yes` to send.
  Over MCP: call `submit` without `confirm`, read the plan, then call again with `confirm=true`.
- Every error has a `fix` field (or a `Fix:` line). Do it, then retry. Do not work around a refusal.
- After a submit fails with exit code 5, run `ck subs --sync` before trying again: Kaggle may have accepted it.
- Files must be inside the project folder. Never try to submit anything from `~/.kaggle`; ck refuses it.
- Save history daily: `ck lb snap`; read it with `ck lb history --json`. Audit what was sent with `ck log --json`.
- Exit codes: 0 ok, 2 usage, 3 not logged in / not joined, 4 daily limit or reserve reached, 5 Kaggle error.
- Details: [skills/compkeeper/SKILL.md](skills/compkeeper/SKILL.md), [SAFETY.md](SAFETY.md).

## For agents changing this repo
- Setup and rules: [CONTRIBUTING.md](CONTRIBUTING.md). Run `pytest` and `ruff check .` before finishing.
- Only `src/compkeeper/adapter.py` imports `kaggle`. Commands are plain functions in `core.py`; `cli.py` and
  `mcp_server.py` stay thin.
- Tests use `FakeAdapter` and invented data. Never submit to Kaggle from tests or examples.
