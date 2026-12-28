# Kaggle notebook stuck on Queued

A saved version waits on Queued until a machine of that type is free. GPU and TPU queues can take a while, and a
queued run already holds one of your session slots. If it sits there for hours, something may be stuck on Kaggle's
side.

## Fix

Without ck: check https://www.kaggle.com/code for other runs holding your slots. If it's been queued for hours, stop
it from its page and save the version again.

With ck: `ck kernels` shows how long each run has been queued. `ck watch` alerts once (`kernel.queued_long`) after
`queued_alert_h` hours (6 by default, set it in user.toml under `[kernels]`). ck never cancels anything itself; the
alert links the page where you can.
