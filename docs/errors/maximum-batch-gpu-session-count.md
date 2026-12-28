# Maximum batch GPU session count of 4 reached

Kaggle runs only a few batch (saved, "Save & Run All") notebook sessions per account at once, per accelerator. The
number in the message is your cap; it depends on the account. Queued sessions count too, so a few runs stuck on
Queued can block a new push.

## Fix

Without ck: open https://www.kaggle.com/code (Your Work) and look for runs that are queued or running. Wait for one
to end, or stop one you don't need from its page. Then push again.

With ck: `ck kernels` lists the runs ck knows about (it also finds your recent ones), and `ck watch --state` has
`allowed_now.push.gpu.sessions_free`. When Kaggle sends this message ck learns your real cap from it. ck never
cancels a run for you.
