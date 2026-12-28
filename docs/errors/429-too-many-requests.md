# 429 Too Many Requests: You have been rate limited

Kaggle's API answers `429 Too Many Requests` when one login makes too many calls in a short time. The kaggle CLI
adds "You have been rate limited. Wait a little while before retrying." It often shows up in a loop that polls
`kaggle competitions submissions` or `kaggle kernels status` every few seconds, or when two tools share one login.

If it happened on a submit, look at your submissions list before sending again, so you don't send it twice.

## Fix

Without ck: wait a few minutes, then poll less often (once every 1 to 5 minutes is plenty for scores and notebook
runs). If more than one script uses the same login, stop the extra ones.

With ck: ck spaces its own calls and backs off on a 429 by itself. The error comes back as `api.rate_limited` with
`retry_after_s`, so an agent knows how long to wait. Instead of polling, run one watcher and read its saved state:

```
ck watch --forever            # or: ck service install --yes
ck watch --state --json       # no Kaggle call while the saved state is fresh
```
