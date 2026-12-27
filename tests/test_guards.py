import pytest

from compkeeper import core
from compkeeper.errors import ApiError, LimitError, UsageError


def used(env, n):
    for i in range(n):
        env.fake.seed_submission(env.clock["t"], f"old {i}")


def test_refuses_when_daily_limit_reached(env):
    used(env, 5)
    with pytest.raises(LimitError) as e:
        core.submit(env.ctx, env.csv(), "m", confirm=True)
    assert e.value.exit_code == 4 and "ck status" in e.value.fix
    assert env.fake.sent == []


def test_refuses_when_only_reserve_left(make_env):
    env = make_env(reserve=2)
    used(env, 3)  # 3 used + reserve 2 >= limit 5
    with pytest.raises(LimitError) as e:
        core.submit(env.ctx, env.csv(), "m", confirm=True)
    assert "reserve" in e.value.message and "reserve" in e.value.fix


def test_allows_when_slot_beyond_reserve(make_env):
    env = make_env(reserve=1)
    used(env, 3)  # 3 + 1 < 5
    out = core.submit(env.ctx, env.csv(), "m", confirm=True)
    assert out["result"] == "sent" and len(env.fake.sent) == 1


def test_limit_is_rechecked_live_right_before_sending(env):
    plan = core.submit(env.ctx, env.csv(), "m")  # plan looks fine...
    assert plan["result"] == "dry_run"
    used(env, 5)  # ...then something else uses every slot
    with pytest.raises(LimitError):
        core.submit(env.ctx, env.csv(), "m", confirm=True)
    assert env.fake.sent == []


def test_limit_comes_from_the_api_not_a_constant(make_env):
    env = make_env(max_daily=2)
    used(env, 2)
    with pytest.raises(LimitError):
        core.submit(env.ctx, env.csv(), "m", confirm=True)


def test_plan_without_confirm_sends_nothing(env):
    plan = core.submit(env.ctx, env.csv(), "my msg")
    assert plan["result"] == "dry_run"
    assert plan["slots_left_after"] == 4 and plan["used_today"] == 0 and plan["daily_limit"] == 5
    assert plan["message"] == "my msg" and plan["check"]["ok"] is True
    assert env.fake.sent == []


def test_allow_submit_false_refuses_but_plans(make_env):
    env = make_env(allow_submit=False)
    plan = core.submit(env.ctx, env.csv(), "m")
    assert plan["blocked"]["message"].startswith("Submitting is turned off")
    with pytest.raises(UsageError) as e:
        core.submit(env.ctx, env.csv(), "m", confirm=True)
    assert "allow_submit = true" in e.value.fix
    with pytest.raises(UsageError):
        core.fill(env.ctx, confirm=True)
    assert env.fake.sent == []


def test_api_failure_is_reported_and_can_be_retried(env):
    env.fake.fail_next_submit = ApiError("boom", "try later")
    with pytest.raises(ApiError):
        core.submit(env.ctx, env.csv(), "m", confirm=True)
    assert [e["kind"] for e in env.ctx.store.events()] == ["submit_failed"]
    out = core.submit(env.ctx, env.csv(), "m", confirm=True)  # a failed attempt may be retried
    assert out["result"] == "sent"


def test_message_is_required_and_code_needs_version(env):
    with pytest.raises(UsageError):
        core.submit(env.ctx, env.csv(), "")
    with pytest.raises(UsageError) as e:
        core.submit(env.ctx, None, "m", kernel="alice/nb")
    assert "-v" in e.value.fix
