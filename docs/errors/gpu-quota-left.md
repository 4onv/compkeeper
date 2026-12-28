# How much Kaggle GPU quota do I have left

Kaggle gives each account a weekly number of GPU hours and TPU hours (shown on your profile's settings page). Running
and queued sessions hold hours too, so "left" is lower than "total minus used" while something runs. The week resets
at a fixed time shown as the quota refresh time.

## Fix

Without ck: check the quota on kaggle.com (Settings, or the accelerator menu in the editor).

With ck: `ck quota` shows used, held by running sessions, left, your own reserve and what's usable, the reset in UTC
and your zone, and this week's hours per notebook. Set a reserve in user.toml so agents leave you some hours:

```toml
[quota]
reserve_gpu_h = 4
```

`ck watch` alerts (`quota.low`) when usable hours drop under `alert_margin_h` (2 by default).
