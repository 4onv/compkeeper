# Notebook Threw Exception

A saved notebook version stopped with an error. Kaggle shows "Notebook Threw Exception" on the version, and the
real reason is in the log: a Python traceback, `CUDA out of memory`, a missing file under `/kaggle/input`, a package
that isn't installed, or `Killed` when it ran out of RAM.

## Fix

Without ck: open the version on kaggle.com and read the log from the bottom, or download it with
`kaggle kernels output <owner>/<notebook> -p out/`. Fix the cause, save a new version.

With ck: track the notebook and ck tells you when it fails, with the last log lines:

```
ck kernels track alice/my-notebook
ck watch
```

The log is saved to `.ck/kernels/alice__my-notebook/v<N>/log.txt` with tokens masked, and `ck kernels` shows how
many error lines it found. A code competition submit of a failed version is refused with `notebook.failed`.
