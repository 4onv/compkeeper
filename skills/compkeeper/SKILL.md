---
name: compkeeper
description: >
  Let your AI agent run a Kaggle competition without burning submissions. Use
  the `ck` (compkeeper) command or its MCP tools to check how many submission
  slots are left, check a file before submitting, send guarded submissions
  (daily limit, reserve, no double submits, audit log), fill unused daily slots
  from a queue file, read the leaderboard history Kaggle does not keep, learn
  a competition's rules (which way scores are better, final picks, sample
  file), wait for scores, get a daily recap and suggested final picks. Works
  with any Kaggle competition; not made by Kaggle.
---

# compkeeper (`ck`)

Use `ck` instead of raw `kaggle competitions submit` when running a competition. It never goes over the daily limit,
never sends the same thing twice, checks the file first, and logs every submit. Safety details: [SAFETY.md](../../SAFETY.md).

## Setup (once per competition)

```bash
pip install compkeeper          # includes the MCP server
kaggle auth login               # ck uses the official kaggle login
ck init <competition-name>      # name from the competition URL; must be joined
```

## Workflow

0. `ck profile --json` once per competition: kind (file, notebook, simulation, no_leaderboard), `direction`
   (higher/lower/unknown), `picks`, `sample`, `file_types`, `output_file`, deadlines. Plan with these: every
   competition differs. If a value looks wrong, tell the person (they fix it in `[profile]` in `ck.toml`).
1. `ck status --json` (or `ck recap --json` at the start of a session): slots left (`slots_usable_now`), reset time,
   pending scores, GPU/TPU quota. `recap` adds new results, best so far, rank change and deadlines.
2. `ck check preds.csv --json`: does the file match the sample submission? Fix problems before submitting.
3. `ck submit preds.csv -m "what this is" --by <your-name> --json`: shows the plan (nothing is sent).
   Add `--yes` to send. Code competitions: `ck submit -k owner/notebook -v 3 -m "msg" --yes`.
4. `ck watch --once --json` after a submit: new results since the last check (`events`, each with `outcome`
   scored / failed / replaced and a one-line `text`) and how many are still `pending`. Call again later until
   pending is 0. `ck subs --sync --json` lists everything.
5. `ck lb snap` daily, then `ck lb history --top 10 --json`: rank, score and gap to #1 / #10 over time.
6. `ck fill` shows what the queue file would send today; `ck fill --yes` sends it. Queue format: one line per
   submission, `file.csv | message` or `-k owner/notebook -v 3 | message`. The same content is sent once, ever; a
   `daily ` prefix lets it go out again each UTC day; lines starting with `#` are comments.
7. `ck log --json`: audit who sent what and when.
8. Near the deadline, `ck picks --json`: suggested final picks with reasons and `how_to_select`. Kaggle has no API
   for choosing them, so pass the instructions to the person; never say the picks were made.

Re-running the same notebook version is a new submission (scores vary by host): use `--again` / `again=true`, or a `daily` queue line.

For code competitions, `output_file` in `ck.toml` names the file your notebook writes (`ck init` sets it from the sample submission, e.g. `submission.parquet`). `-f` on the command line, `output_file` in MCP, or `-f` on a queue line override it. If it is wrong Kaggle answers 400 and ck says so.

Before a notebook is sent, ck checks that the saved version finished and wrote `output_file`. If it refuses, the fix
says what to do (wait for the run, fix the error and save a new version, or write the right file).

After the final deadline, submissions are allowed only while Kaggle still scores them; the plan says "late" and
they don't count on the leaderboard.

## MCP tools (`ck mcp`)

`status`, `profile`, `subs`, `watch`, `recap`, `picks`, `lb_snap`, `lb_history`, `check_submission`, `fill_plan`,
`submit`, `log`. `watch` checks once and returns (it never waits or notifies). Call `submit` without
`confirm` to get the plan; call it again with `confirm=true` to send. Pass `by` with your agent name. `again=true` re-runs content that was already sent; every other guard still applies.

## Rules for agents

- Every JSON result has `"schema": "ck/1"` and `"ok"`. On errors read `error.fix` and do it; do not work around a refusal.
- Exit codes: 0 ok, 2 usage, 3 not logged in / not joined, 4 limit or reserve reached, 5 Kaggle error.
- Do not change `reserve`, `allow_submit`, `check_notebook`, `[watch]` or `[profile]` in `ck.toml` yourself: they
  are the human's controls.
- Files must be inside the project folder and match the competition's sample file type; Kaggle credential files are
  always refused. You cannot override this (`--allow-outside` is for people only).
- If `ck` says an earlier run was interrupted, run `ck subs --sync` first: it matches the submit against Kaggle's
  list. Use `--again` only if the submission is really missing from Kaggle.
- `ck check FILE --refresh` downloads the competition's sample file again if the host changed it.
