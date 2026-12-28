# The log is empty

The kaggle CLI prints "The log is empty. A queued or running session has no saved log yet" when you ask for the
log of a version that hasn't finished. Kaggle saves the log when the run ends.

## Fix

Without ck: wait for the run to end (`kaggle kernels status <owner>/<notebook>`), or stream it live with
`kaggle kernels logs <owner>/<notebook> -f`.

With ck: `ck kernels fetch owner/notebook/vN` refuses with `notebook.not_finished` until the run ends. If the
notebook is tracked, ck fetches the log by itself the moment the run ends, so you don't have to come back.
