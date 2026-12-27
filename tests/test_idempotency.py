from datetime import timedelta
from pathlib import Path

import pytest

from compkeeper import core
from compkeeper.errors import ApiError, UsageError
from compkeeper.queue import Entry


def test_same_file_and_message_is_sent_once(env):
    core.submit(env.ctx, env.csv(), "m", confirm=True)
    again = core.submit(env.ctx, env.csv(), "m", confirm=True)
    assert again["result"] == "skipped" and again["reason"] == "already_sent"
    assert len(env.fake.sent) == 1


def test_same_content_with_a_new_message_is_still_the_same_submission(env):
    core.submit(env.ctx, env.csv(), "m", confirm=True)
    assert core.submit(env.ctx, env.csv(), "other message", confirm=True)["result"] == "skipped"
    assert core.submit(env.ctx, env.csv(), "m", confirm=True, again=True)["result"] == "sent"
    env.csv("q.csv")  # different content is a different submission
    assert core.submit(env.ctx, "q.csv", "m", confirm=True)["result"] == "sent"
    assert len(env.fake.sent) == 3


def test_crash_after_kaggle_accepted_never_double_submits(env):
    env.fake.crash_after_submit = True
    with pytest.raises(SystemExit):
        core.submit(env.ctx, env.csv(), "m", confirm=True)
    env.open()  # a new process, same .ck/state.db
    out = core.submit(env.ctx, env.csv(), "m", confirm=True)
    assert out["result"] == "skipped"
    assert len(env.fake.sent) == 1


def test_crash_before_kaggle_confirmed_asks_instead_of_guessing(env):
    ctx = env.ctx
    entry = Entry("m", file=env.csv(), resolved=Path(env.csv()))
    key = core._key(ctx, entry)
    ctx.store.claim_key(key, "example-comp", "2026-03-10T11:59:00Z", "m", "cli")  # pending, never sent
    with pytest.raises(UsageError) as e:
        core.submit(ctx, env.csv(), "m", confirm=True)
    assert "ck subs --sync" in e.value.fix and "--again" in e.value.fix
    assert env.fake.sent == []
    core.submit(ctx, env.csv(), "m", confirm=True, again=True)  # the human's explicit override
    assert len(env.fake.sent) == 1


def test_fill_rerun_and_crash_do_not_double_submit(env):
    env.csv("a.csv")
    env.csv("b.csv")
    (env.root / "fill_queue.txt").write_text("a.csv | A\nb.csv | B\n", encoding="utf-8")
    env.fake.crash_after_submit = True
    with pytest.raises(SystemExit):
        core.fill(env.ctx, confirm=True)
    env.open()
    core.fill(env.ctx, confirm=True)
    core.fill(env.ctx, confirm=True)
    assert [s["message"] for s in env.fake.sent] == ["A", "B"]


def _pending(env, message="m", minutes_ago=0, tag=0):
    """A submit that was interrupted: the key is pending and Kaggle's answer was lost."""
    key = f"example-comp:file:pending-{message.strip()}-{minutes_ago}-{tag}"
    created = (env.clock["t"] - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
    env.ctx.store.claim_key(key, "example-comp", created, message, "cli")
    return key


def test_matching_ignores_whitespace_and_tolerates_a_fast_pc_clock(env):
    for minutes_fast in (6, 9):  # the PC clock runs ahead, so Kaggle's time is earlier than ck's
        key = _pending(env, "  m  ", minutes_ago=minutes_fast)
        env.fake.seed_submission(env.clock["t"] - timedelta(minutes=2 * minutes_fast), "m ")
        assert core.subs(env.ctx, sync=True)["reconciled"][-1]["result"] == "sent"
        assert env.ctx.store.key_state(key)["state"] == "sent"
        env.advance(hours=1)


def test_submission_message_is_stored_trimmed(env):
    core.submit(env.ctx, env.csv(), "  padded  ", confirm=True)
    assert env.fake.sent[0]["message"] == "padded"
    assert core.log(env.ctx)["events"][0]["message"] == "padded"


def test_unrelated_new_submission_in_the_window_blocks_the_release(env):
    key = _pending(env, "mine")
    env.fake.seed_submission(env.clock["t"] + timedelta(minutes=5), "someone else, from the website")
    env.advance(minutes=31)
    assert core.subs(env.ctx, sync=True)["reconciled"][0]["result"] == "check"
    assert env.ctx.store.key_state(key)["state"] == "pending"  # not released
    env.fake.lose_reply_after_submit = ApiError("timed out", "")  # a real interrupted submit of notebook v1
    with pytest.raises(ApiError):
        core.submit(env.ctx, None, "n", kernel="alice/nb", version=1, confirm=True)
    env.fake._subs.clear()  # ...that Kaggle never listed
    env.advance(minutes=1)
    env.fake.seed_submission(env.clock["t"], "someone else, from the website")
    env.advance(minutes=31)
    with pytest.raises(UsageError) as e:
        core.submit(env.ctx, None, "n", kernel="alice/nb", version=1, confirm=True)
    assert "ck subs --sync" in e.value.fix and "--again" in e.value.fix


def test_nothing_new_in_the_window_still_releases_after_30_minutes(env):
    key = _pending(env, "mine")
    env.fake.seed_submission(env.clock["t"] - timedelta(minutes=20), "much older")  # outside the window
    env.advance(minutes=31)
    assert core.subs(env.ctx, sync=True)["reconciled"][0]["result"] == "failed"
    assert env.ctx.store.key_state(key)["state"] == "failed"


def test_one_kaggle_submission_cannot_settle_two_pending_keys(env):
    first = _pending(env, "same")
    second = _pending(env, "same ", tag=1)
    env.fake.seed_submission(env.clock["t"] + timedelta(minutes=1), "same")
    results = [r["result"] for r in core.subs(env.ctx, sync=True)["reconciled"]]
    assert sorted(results) == ["check", "sent"]
    states = {env.ctx.store.key_state(k)["state"] for k in (first, second)}
    assert states == {"sent", "pending"}
    entry = core.log(env.ctx)["events"][-1]
    assert entry["result"] == "unclear" and "share one Kaggle submission" in entry["detail"]


def test_log_shows_unclear_outcomes_clearly_labelled(env):
    env.fake.lose_reply_after_submit = ApiError("timed out", "")
    with pytest.raises(ApiError):
        core.submit(env.ctx, env.csv(), "m", confirm=True)
    entry = core.log(env.ctx)["events"][0]
    assert entry["result"] == "unclear" and "ck subs --sync" in entry["detail"]
    from compkeeper import render

    assert "unclear: check `ck subs --sync`" in render.log(core.log(env.ctx), "UTC")


def test_notebook_rerun_needs_again(env):
    first = core.submit(env.ctx, None, "m", kernel="alice/nb", version=1, confirm=True)
    assert first["result"] == "sent"
    assert core.submit(env.ctx, None, "m", kernel="alice/nb", version=1, confirm=True)["result"] == "skipped"
    assert core.submit(env.ctx, None, "m", kernel="alice/nb", version=1, confirm=True, again=True)["result"] == "sent"
