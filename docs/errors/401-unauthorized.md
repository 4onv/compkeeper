# 401 Unauthorized from the Kaggle API

Kaggle didn't accept the login. The key in `~/.kaggle/kaggle.json` (or in `KAGGLE_USERNAME` / `KAGGLE_KEY`) is
wrong, expired or was revoked. Making a new legacy API key on kaggle.com expires the old one, so a second computer
or a CI secret with the old key starts getting 401.

## Fix

Without ck: run `kaggle auth login`, or make a new token at https://www.kaggle.com/settings (API section) and put it
where the kaggle CLI looks. Then try `kaggle competitions list` to confirm.

With ck: `ck doctor` checks the login and says which fix applies. The error id is `auth.rejected` (and
`auth.missing` when there's no login at all).
