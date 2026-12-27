import pytest

from compkeeper import core
from compkeeper.errors import UsageError


def test_same_file_and_message_is_sent_once(env):
    core.submit(env.ctx, env.csv(), "m", confirm=True)
    again = core.submit(env.ctx, env.csv(), "m", confirm=True)
    assert again["result"] == "skipped" and again["reason"] == "already_sent"
    assert len(env.fake.sent) == 1


def test_again_flag_and_new_message_allow_a_resend(env):
    core.submit(env.ctx, env.csv(), "m", confirm=True)
    core.submit(env.ctx, env.csv(), "m2", confirm=True)
    core.submit(env.ctx, env.csv(), "m", confirm=True, again=True)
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
    key = f"submit:example-comp:{core._file_hash(__import__('pathlib').Path(env.csv()))}:{core._short_hash('m')}"
    ctx.store.claim_key(key, "example-comp", "2026-03-10T11:59:00Z", "m", "cli")  # pending, never sent
    with pytest.raises(UsageError) as e:
        core.submit(ctx, env.csv(), "m", confirm=True)
    assert "--again" in e.value.fix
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
