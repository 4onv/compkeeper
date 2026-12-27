<!-- mcp-name: io.github.James-Liebel/compkeeper -->
# compkeeper (`ck`)

**Let your AI agent run your Kaggle competition without burning your submissions.**

compkeeper is a small open-source command-line tool and Python library that works with Kaggle. It has two main features:

1. **Guarded submits** for you and your agent (`ck submit`, `ck fill`, MCP). It can't go over the daily limit or the
   slots you reserve, it never sends the same thing twice, it checks your file first, it logs every submit, and it only
   shows a plan until you say `--yes`.
2. **The leaderboard history Kaggle doesn't keep** (`ck lb snap`, `ck lb history`). Your rank and score over time, and
   the gap to #1 and #10.

It also gives you the basics: `ck status` (slots left, reset time, pending scores, GPU/TPU quota), `ck subs`,
`ck log`, `ck export`, and `ck demo`. Every command has `--json`. `ck mcp` runs an MCP server for Claude Code, Codex,
Cursor and other agents.

## Is it safe?

Read [SAFETY.md](SAFETY.md) for the plain-language version. In short:

- It only talks to Kaggle's official API, through the official `kaggle` package.
- It never reads, stores or sends your API token. The `kaggle` package handles login.
- No telemetry and no other network calls. (A test checks that only one file can reach the network.)
- Guards are always on: the daily limit is re-checked live right before every submit, nothing is submitted twice, the
  file is checked against the competition's sample submission, and every submit is logged in `.ck/state.db`.
- You stay in control: `reserve = N` keeps N slots free for you; `allow_submit = false` makes ck read-only.
- It is small and readable: about 2,000 lines of Python, standard library plus `kaggle`.
- Releases are built by GitHub Actions and published with PyPI Trusted Publishing and build provenance.

## 60-second quickstart

```bash
pip install compkeeper
kaggle auth login              # once; ck uses the official kaggle login
ck demo                        # try it on invented data first (no Kaggle account used)

mkdir my-comp && cd my-comp
ck init titanic                # the name from the competition URL; you must have joined it
ck status                      # slots left today, reset time, quota
ck lb snap                     # save a leaderboard snapshot (run it daily)
ck lb history --top 10         # your rank/score over time and the gap to #1 and #10

ck submit preds.csv -m "first try"          # shows a plan only
ck submit preds.csv -m "first try" --yes    # really sends it
```

Python 3.11 or newer. Time zones: Kaggle's daily count resets at 00:00 UTC; ck stores UTC and can show your own zone
(`display_tz` in `ck.toml`).

## Commands

| Command | What it does | Changes anything on Kaggle? |
|---|---|---|
| `ck submit FILE -m MSG [--yes]` | one guarded submission (`-k owner/notebook -v N` for code competitions) | only with `--yes` |
| `ck fill [--yes]` | uses today's unused slots from your queue file | only with `--yes` |
| `ck lb snap` / `ck lb history [--top N]` | save / show leaderboard history | no |
| `ck status` | slots used and left, reset countdown, pending scores, GPU/TPU quota | no |
| `ck subs [--sync]` | your submissions and scores; `--sync` records new scores | no |
| `ck check FILE` | checks a file against the sample submission | no |
| `ck log` | who submitted what and when (audit trail) | no |
| `ck export [--format csv\|json]` | copy your saved history out | no |
| `ck init NAME` / `ck demo` / `ck mcp` | set up / try it / run the agent server | no |

Add `--json` to any command. JSON always has `"schema": "ck/1"` and `"ok"`. Exit codes: 0 ok, 1 unexpected bug,
2 bad usage, 3 not logged in or not joined, 4 daily limit reached, 5 Kaggle error. Every error prints a `Fix:` line
with what to do next. ck never asks questions, so it is safe in scripts and agents.

### The fill queue

`ck fill` reads `fill_queue.txt` (set another name with `fill_queue` in `ck.toml`). One entry per line:

```text
# comments and blank lines are ignored
preds/baseline.csv | baseline        # a file: "path | message"
-k alice/my-notebook -v 3 | try 3    # a code competition: notebook and version
once preds/special.csv | special     # "once": used at most one time, ever
```

Normal lines are used at most once per UTC day, in order, until the free slots run out. File paths cannot contain
spaces. `ck fill` without `--yes` only prints the plan. To run it every day, see [docs/scheduling.md](docs/scheduling.md).

### The pre-submit file check

For file competitions ck downloads `sample_submission.csv` once (read-only) and caches it in `.ck/`. A CSV must have the
same column names and row count, or ck refuses and tells you why. Parquet sample files are not checked in v0.1. Code
competitions skip the check.

## Use with Claude Code / Codex / Cursor

```bash
pip install "compkeeper[mcp]"
cd my-comp && ck init titanic
```

Claude Code:

```bash
claude mcp add compkeeper -- ck mcp --dir /path/to/my-comp
```

Codex (`~/.codex/config.toml`):

```toml
[mcp_servers.compkeeper]
command = "ck"
args = ["mcp", "--dir", "/path/to/my-comp"]
```

Cursor (`.cursor/mcp.json`) and most other clients:

```json
{ "mcpServers": { "compkeeper": { "command": "ck", "args": ["mcp", "--dir", "/path/to/my-comp"] } } }
```

Tools: `status`, `subs`, `lb_snap`, `lb_history`, `check_submission`, `fill_plan`, `submit`, `log`. The `submit` tool
returns a plan unless the agent passes `confirm=true`; then it submits on its own, with the same guards as the CLI.
Agents can also use [skills/compkeeper/SKILL.md](skills/compkeeper/SKILL.md), [AGENTS.md](AGENTS.md) and
[llms.txt](llms.txt). To keep slots away from your agent, set `reserve = 2` in `ck.toml`; to stop all submitting,
set `allow_submit = false`.

## Settings (`ck.toml`)

```toml
competition = "titanic"
reserve = 0              # slots ck will never use
allow_submit = true      # false = read-only
fill_queue = "fill_queue.txt"
display_tz = "UTC"       # e.g. "America/Chicago"; only changes how times are shown
```

## Your data

Everything is in `.ck/state.db` (SQLite) next to `ck.toml`. `ck export` copies it out. Delete the `.ck` folder to
erase it. All times are stored in UTC.

## Development

```bash
pip install -e ".[mcp]" pytest ruff
pytest && ruff check .
```

See [CONTRIBUTING.md](CONTRIBUTING.md) and [ROADMAP.md](ROADMAP.md). Licensed under Apache-2.0.
compkeeper is an independent tool that works with Kaggle; it is not made or endorsed by Kaggle.
