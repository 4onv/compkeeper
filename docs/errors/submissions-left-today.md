# How many Kaggle submissions do I have left today

Every competition has its own daily limit (often 5), the count resets at 00:00 UTC, and some competitions also cap
the total. Kaggle refuses submissions over the limit, so it's worth checking before a batch.

## Fix

Without ck: `kaggle competitions submission-limits <competition>` (kaggle 2.2.6 or newer) shows the limit and what's
left. The reset is 00:00 UTC whatever your time zone.

With ck: `ck status` shows used, the limit, what ck may still use after your reserve, and the reset in your zone.
`ck submit` checks again right before it sends, and refuses with `limit.daily`, `limit.reserve`, `limit.lifetime`
or `limit.yours` (your own cap from user.toml), each with `retry_after_s`. More: [the daily limit
page](../kaggle-daily-submission-limit.md) and [what each `ck status` line means](../reading-ck-status.md).
