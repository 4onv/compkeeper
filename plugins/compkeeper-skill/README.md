# compkeeper skill

```
/plugin marketplace add James-Liebel/compkeeper
/plugin install compkeeper-skill@compkeeper
```

A skill for Kaggle competition work. When Kaggle comes up, it tells Claude to use `ck` (compkeeper) instead of raw
`kaggle competitions submit`, so it checks how many submissions are left, keeps your reserve slots free, never sends
the same file twice, and checks the file against the sample first. It also covers watching notebook runs, GPU quota,
leaderboard history and final picks.

Not made by Kaggle. compkeeper is an independent open-source tool that works with Kaggle through the official
`kaggle` package.

## Example prompts

- "How many Kaggle submissions do I have left today, and when does the count reset?"
- "Check preds.csv against the sample submission, then show me the submit plan. Don't send it yet."
- "Did my notebook run on Kaggle finish? If it failed, show me the end of its log."
- "How has my leaderboard rank changed this week, and how far am I behind 10th place?"
- "The deadline is close. Which two submissions should I pick as finals, and how do I select them?"

## Try it without a Kaggle account

```bash
pip install compkeeper
mkdir ck-practice && cd ck-practice
ck init --demo                 # a practice folder on an invented competition: nothing reaches kaggle.com
ck status
ck check preds_example.csv
ck submit preds_example.csv -m "first try"     # shows the plan; nothing is sent without --yes
```

Every command in the skill works in that folder. `ck demo` prints a short tour of the same data.

## What runs, what is sent, what is stored

- **Runs:** the skill has no MCP server, hooks or scripts, and runs nothing by itself. It tells Claude which `ck`
  commands to use, and Claude runs them in your shell with your usual permission prompts. If `ck` isn't
  installed, Claude asks you before running `pip install compkeeper`.
- **Sent:** `ck` talks to Kaggle only through the official `kaggle` package and its login. A submit is only sent
  after you agree (`--yes`, or `confirm=true` over MCP). Two other network calls, both optional: a webhook you set
  up yourself, and downloading your own notebook outputs from the links Kaggle gives.
- **Stored:** a `.ck/` folder in your competition folder: the submission log, leaderboard snapshots (public team
  names, ranks and scores) and notebook logs with secrets masked. Nothing leaves your machine except the calls
  above.
- **Never:** no telemetry, and `ck` never reads, stores or sends your Kaggle API token.

Full details: [SAFETY.md](https://github.com/James-Liebel/compkeeper/blob/main/SAFETY.md).

## Troubleshooting

- `ck doctor` lists anything missing (login, joined competition, config) with the fix for each.
- "Not joined": open the competition on Kaggle, join it and accept the rules, then run `ck init` again.
- `ck` not found on Windows (Application Control can block `ck.exe`): use `python -m compkeeper` the same way.
- Every error has an id and a fix: [error list](https://github.com/James-Liebel/compkeeper/blob/main/docs/errors/README.md).

## Support

Questions and bugs: [GitHub issues](https://github.com/James-Liebel/compkeeper/issues). Security reports:
[SECURITY.md](https://github.com/James-Liebel/compkeeper/blob/main/SECURITY.md).
