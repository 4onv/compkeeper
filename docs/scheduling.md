# Run ck on a schedule

ck has no background process. Let your computer run the same commands every day. All of them are safe to run twice.

## Linux / macOS (cron)

`crontab -e`, then (adjust the path; times are your computer's local time):

```cron
5 0 * * *  cd /path/to/my-comp && ck lb snap
30 0 * * * cd /path/to/my-comp && ck fill --yes --by cron
0 12 * * * cd /path/to/my-comp && ck subs --sync
```

Kaggle's daily count resets at 00:00 UTC, so schedule `ck fill` a little after that in UTC. Run `ck fill` (no `--yes`)
by hand for a week first and read the plan.

## Windows (Task Scheduler)

```powershell
schtasks /Create /SC DAILY /ST 19:05 /TN "ck lb snap" /TR "cmd /c cd /d C:\path\to\my-comp && ck lb snap"
```

Use the same pattern for `ck fill --yes --by scheduler`.
