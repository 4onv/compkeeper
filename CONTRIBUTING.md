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

## Your first pull request

Issues labelled [`good first issue`](https://github.com/James-Liebel/compkeeper/labels/good%20first%20issue) are small
and don't touch the submit path, so you can't break anyone's slots with them. Issues labelled
[`help wanted`](https://github.com/James-Liebel/compkeeper/labels/help%20wanted) are bigger, and I'd like to talk
about the approach in the issue before you write code.

How I'd go about one:

1. Comment on the issue so two people don't do the same work. I'll reply within 48 hours.
2. Run `ck demo` to see how the output looks today. `src/compkeeper/demo.py` builds the fake competition it uses,
   which is handy for trying changes without a Kaggle account.
3. Write the test first in `tests/`, using `FakeAdapter`. Look at a nearby test and copy its shape.
4. Keep the change small. One feature or fix per pull request is much easier to review.
5. Run `pytest && ruff check . && ruff format --check .` and open the pull request. Say what you changed and how you
   checked it.

If you get stuck, ask in the issue. A half-done pull request with a question is fine.

## License

By contributing you agree your work is licensed under Apache-2.0 (section 5 of the licence); there is no CLA.
We aim to reply to new issues and pull requests within 48 hours.
