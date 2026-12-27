# Is compkeeper safe?

This page explains, in plain words, what `ck` can and cannot do to your Kaggle account, and how to check each claim.

## What ck can do to your account

- **Read:** your submissions and scores, the public leaderboard, your competition limits, your GPU/TPU quota, and the
  competition's `sample_submission.csv`.
- **Write (only one thing):** submit a file or a notebook version to the competition you named in `ck.toml`, and only
  when you (or your agent) pass `--yes` / `confirm=true`, and only if `allow_submit = true`.

## What ck cannot do

It cannot delete anything, change your profile, join competitions, publish notebooks, or touch other competitions. It has
no code for those. It never reads, stores or sends your API token: login belongs to the official `kaggle` package. It has
no telemetry and makes no network calls except through that package.

## The guards, and the test that proves each one

| Guard | What it means | Tests (in `tests/`) |
|---|---|---|
| Daily limit | The limit comes from Kaggle, not a constant. Never exceeded. | `test_refuses_when_daily_limit_reached`, `test_limit_comes_from_the_api_not_a_constant` |
| Live re-check | The used count is read from Kaggle again right before each submit, so a second agent or a web submit can't be raced. | `test_limit_is_rechecked_live_right_before_sending`, `test_fill_stops_cleanly_when_slots_vanish` |
| Reserve | `reserve = N` slots are never used. | `test_refuses_when_only_reserve_left`, `test_allows_when_slot_beyond_reserve`, `test_fill_uses_only_free_slots_and_keeps_reserve` |
| No double submit | Each submit has a key stored in SQLite. A re-run, a retry or a crash can't send it twice. | `test_same_file_and_message_is_sent_once`, `test_crash_after_kaggle_accepted_never_double_submits`, `test_fill_rerun_and_crash_do_not_double_submit` |
| No guessing after a crash | If a run stopped before Kaggle confirmed, ck asks you instead of guessing. | `test_crash_before_kaggle_confirmed_asks_instead_of_guessing` |
| File check | The file must exist, not be empty, and match the sample submission's columns and row count. | `test_wrong_columns_refused`, `test_wrong_row_count_refused`, `test_missing_and_empty_files_refused` |
| Plan first | Without `--yes` / `confirm=true`, nothing is sent. | `test_plan_without_confirm_sends_nothing`, `test_submit_dry_run_then_yes`, `test_tools_exist_and_submit_is_two_step` |
| Read-only mode | `allow_submit = false` blocks every send, from the CLI and from agents. | `test_allow_submit_false_refuses_but_plans`, `test_mcp_cannot_submit_when_allow_submit_false` |
| Daily reset | The count resets at 00:00 UTC, exactly like Kaggle's. | `test_count_resets_at_the_utc_day_boundary` |
| Everything logged | Who (`--by` or the agent name), what, when, and the result. See it with `ck log`. | `test_log_shows_who_what_result` |
| Failures are safe | If Kaggle says no, nothing is marked sent; you can retry. | `test_api_failure_is_reported_and_can_be_retried` |
| No secrets, one network door | Only `adapter.py` imports `kaggle`; no source file reads credentials or opens its own network connection. | `test_only_the_adapter_imports_kaggle`, `test_ck_never_reads_credentials_or_environment_secrets`, `test_no_network_libraries_outside_the_adapter` |

Writes are never retried automatically, because a retry could double-submit. Reads are retried a few times with
waiting, and calls are spaced out so ck stays within Kaggle's rate limits.

## Where your data is stored, and how to delete it

In the `.ck/` folder next to `ck.toml`: `state.db` (leaderboard snapshots, quota snapshots, an event log, submit keys)
and a cached copy of the sample submission's shape. Nothing is sent anywhere. Run `ck export` to copy it out, and delete
the `.ck` folder to erase it. Add `.ck/` to `.gitignore` if your project is a git repo.

## Read-only mode

Put `allow_submit = false` in `ck.toml`. Then ck only reads and shows plans. You can also keep some slots free for
yourself with `reserve = 2`.

## How to verify a release

- Releases are built by GitHub Actions and uploaded with PyPI Trusted Publishing: there is no PyPI token on anyone's
  laptop. Each release has build provenance attestations: on PyPI, open the file list and look for the provenance
  badge, or run `gh attestation verify <file> --repo James-Liebel/compkeeper`.
- Compare the version with the tag and [CHANGELOG.md](CHANGELOG.md).
- The code is small (about 2,000 lines): read `adapter.py` (the only network door) and `core.py` (the guards).
- Found a problem? See [SECURITY.md](SECURITY.md).
