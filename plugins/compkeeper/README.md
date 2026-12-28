# compkeeper plugin

```
/plugin marketplace add James-Liebel/compkeeper
/plugin install compkeeper@compkeeper
```

Kaggle competitions in Claude Code. This plugin adds the compkeeper skill and the `ck` MCP server, so Claude checks
how many submissions are left before it submits, never goes over the daily limit or sends the same file twice,
watches your notebook runs on Kaggle and fetches their logs, and keeps the leaderboard history Kaggle doesn't keep.

You need a Kaggle login (`kaggle auth login`) and `uv` installed, because the server runs with
`uvx --from compkeeper ck mcp`. Then in your competition folder run `ck init <competition>` (or `ck init --demo` to
try it on invented data). The server uses the folder Claude Code was opened in.

Not made by Kaggle. Source, docs and safety notes: https://github.com/James-Liebel/compkeeper
