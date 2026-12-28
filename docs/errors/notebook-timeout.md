# Kaggle notebook stopped at the time limit

A saved notebook session has a time limit: 12 hours for CPU and GPU, 9 hours for TPU (Kaggle's documented limits;
competitions with code submissions often set a shorter one). At the limit the session stops and the version fails.

## Fix

Without ck: time the slow parts on a smaller sample, save checkpoints to `/kaggle/working`, and split long training
into versions that each finish in time.

With ck: `ck kernels` shows how long each run went (from ck's checks, so about right, not exact). If your account
has different limits, set them once in user.toml:

```toml
[account]
session_hours = { gpu = 12, tpu = 9 }
```
