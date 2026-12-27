# Contributing

Thanks for helping! compkeeper stays small on purpose: few features, each one boringly reliable.

## Set up

```bash
git clone https://github.com/James-Liebel/compkeeper && cd compkeeper
pip install -e . pytest ruff
pytest && ruff check . && ruff format --check .
```

Tests never touch the network: they use `FakeAdapter`. Please keep it that way, and use invented data only
(competition `example-comp`, made-up teams). Never put real submissions or leaderboards in fixtures.

## Rules of the road

- Plain code: short functions, plain-English names, no clever abstractions, no new dependencies without an issue first.
- Only `adapter.py` may import `kaggle`. A submit must never be retried unless Kaggle clearly refused it.
- Every refusal or error says what to do next (`fix`).
- Anything that can submit needs a test for the limit, the reserve and idempotency.
- A change to the store needs a new numbered migration (never edit a shipped one).
- New features need an issue from a real user first. See [ROADMAP.md](ROADMAP.md). Good first issues are labelled.

By contributing you agree your work is licensed under Apache-2.0 (section 5 of the licence); there is no CLA.
We aim to reply to new issues and pull requests within 48 hours.
