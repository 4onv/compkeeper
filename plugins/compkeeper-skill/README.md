# compkeeper skill

```
/plugin marketplace add James-Liebel/compkeeper
/plugin install compkeeper-skill@compkeeper
```

A skill for Kaggle competition work. When Kaggle comes up, it tells Claude to use `ck` (compkeeper) instead of raw
`kaggle competitions submit`, so it checks how many submissions are left, keeps your reserve slots free, never sends
the same file twice, and checks the file against the sample first. It also covers watching notebook runs, GPU quota,
leaderboard history and final picks.

The skill has no MCP server and runs nothing by itself. If `ck` isn't installed, Claude asks you before running
`pip install compkeeper`.

Not made by Kaggle. Source, docs and safety notes: https://github.com/James-Liebel/compkeeper
