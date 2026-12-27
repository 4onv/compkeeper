## What this changes

<!-- One or two sentences. Link the issue: "Closes #12". -->

## How I checked it

<!-- The tests you added or ran, and any command you tried (ck demo output is fine). -->

## Checklist

- [ ] `pytest`, `ruff check .` and `ruff format --check .` pass
- [ ] New behaviour has a test using `FakeAdapter` and invented data (no network)
- [ ] Errors and refusals say what to do next
- [ ] If it can submit: tests for the daily limit, the reserve and idempotency
- [ ] If the store changed: a new numbered migration
- [ ] README / CHANGELOG updated if users will notice
- [ ] No new dependencies (or we agreed on it in an issue)
