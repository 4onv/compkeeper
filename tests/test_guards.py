from datetime import UTC, datetime

import pytest

from compkeeper import core
from compkeeper.errors import ApiError, AuthError, LimitError, UsageError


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


def test_definite_rejection_can_be_retried(env):
    env.fake.fail_next_submit = ApiError("Kaggle said no", "fix it", definite=True)
    with pytest.raises(ApiError):
        core.submit(env.ctx, env.csv(), "m", confirm=True)
    assert [e["kind"] for e in env.ctx.store.events()] == ["submit_failed"]
    assert core.submit(env.ctx, env.csv(), "m", confirm=True)["result"] == "sent"


def test_lost_reply_never_double_submits(env):
    """Kaggle accepted the file but the answer was lost (timeout): the next run must not send it again."""
    env.fake.lose_reply_after_submit = ApiError("timed out", "run ck subs --sync")
    with pytest.raises(ApiError):
        core.submit(env.ctx, env.csv(), "m", confirm=True)
    assert len(env.fake.sent) == 1
    assert [e["kind"] for e in env.ctx.store.events()] == ["submit_unknown"]
    out = core.submit(env.ctx, env.csv(), "m", confirm=True)  # Kaggle lists it, so it is reconciled, not resent
    assert out["result"] == "skipped" and len(env.fake.sent) == 1


def test_unknown_outcome_that_never_reached_kaggle_is_released_after_30_minutes(env):
    env.fake.fail_next_submit = ApiError("timed out", "run ck subs --sync")  # nothing was accepted
    with pytest.raises(ApiError):
        core.submit(env.ctx, env.csv(), "m", confirm=True)
    with pytest.raises(UsageError) as e:
        core.submit(env.ctx, env.csv(), "m", confirm=True)
    assert "ck subs --sync" in e.value.fix
    env.advance(minutes=31)
    assert core.subs(env.ctx, sync=True)["reconciled"][0]["result"] == "failed"
    assert core.submit(env.ctx, env.csv(), "m", confirm=True)["result"] == "sent"


def test_real_adapter_treats_upload_failure_as_definite_and_trusts_ref():
    from types import SimpleNamespace

    from kaggle.api.kaggle_api_extended import KaggleApi

    from compkeeper.adapter import _ref_or_raise

    failed = SimpleNamespace(message=KaggleApi.COMPETITION_SUBMIT_UPLOAD_FAILED_MESSAGE, ref=None)
    with pytest.raises(ApiError) as e:
        _ref_or_raise(failed)
    assert e.value.definite
    # a success message that merely contains words like "failure" is still a success
    assert _ref_or_raise(SimpleNamespace(message="Successfully submitted to Failures and Errors 101", ref=77)) == 77


def test_http_errors_are_definite_only_for_4xx():
    from compkeeper.adapter import _translate

    class Http(Exception):
        def __init__(self, status):
            self.response = type("R", (), {"status_code": status})()

    assert _translate(Http(400), 400).definite and _translate(Http(404), 404).definite
    assert not _translate(Http(500), 500).definite and not _translate(TimeoutError("x"), None).definite
    assert _translate(Http(403), 403).definite  # AuthError: Kaggle refused


def test_adapter_calls_never_write_to_stdout(capsys):
    """kaggle prints progress text; on stdout it would corrupt the MCP stream."""
    import sys

    from compkeeper.adapter import KaggleAdapter

    out = KaggleAdapter(min_interval=0)._call(lambda: print("noise from kaggle") or 5)
    captured = capsys.readouterr()
    assert out == 5 and captured.out == "" and "noise from kaggle" in captured.err
    assert sys.stdout is not None


def test_not_joined_closed_and_zero_allowance_get_clear_messages(env):
    env.fake.joined = False
    with pytest.raises(AuthError) as e:
        core.submit(env.ctx, env.csv(), "m", confirm=True)
    assert "Join Competition" in e.value.fix
    env.fake.joined = True
    env.open()
    env.fake.deadline = datetime(2020, 1, 1, tzinfo=UTC)
    env.fake.submissions_disabled = True  # Kaggle turned submissions off after the close
    with pytest.raises(UsageError) as e:
        core.submit(env.ctx, env.csv(), "m", confirm=True)
    assert "closed" in e.value.message
    env.fake.deadline = datetime(2100, 1, 1, tzinfo=UTC)
    env.fake.submissions_disabled = False
    env.open()
    env.fake.max_daily = 0  # Kaggle reports no allowance at all (no team / rules not accepted)
    with pytest.raises(UsageError) as e:
        core.submit(env.ctx, env.csv(), "m", confirm=True)
    assert "accepted the rules" in e.value.fix


def test_two_ck_processes_cannot_submit_at_once(env):
    from compkeeper.lock import file_lock

    with file_lock(env.cfg.state_dir / "submit.lock"):
        with pytest.raises(UsageError) as e:
            with file_lock(env.cfg.state_dir / "submit.lock", timeout=0.4):
                pass
        assert "Another ck" in e.value.message
    with file_lock(env.cfg.state_dir / "submit.lock", timeout=0.4):
        pass  # free again once the first holder is done


def test_submit_holds_the_lock_while_sending(env):
    from compkeeper.lock import file_lock

    with file_lock(env.cfg.state_dir / "submit.lock"):
        env.cfg.state_dir.mkdir(exist_ok=True)
        import compkeeper.core as c

        real = c.file_lock
        c.file_lock = lambda p, timeout=0.3: real(p, 0.3)
        try:
            with pytest.raises(UsageError):
                core.submit(env.ctx, env.csv(), "m", confirm=True)
        finally:
            c.file_lock = real
    assert env.fake.sent == []


def test_message_is_required_and_code_needs_version(env):
    with pytest.raises(UsageError):
        core.submit(env.ctx, env.csv(), "")
    with pytest.raises(UsageError) as e:
        core.submit(env.ctx, None, "m", kernel="alice/nb")
    assert "-v" in e.value.fix
    for bad_version in (0, -1):  # version 0 must be refused, not silently dropped
        with pytest.raises(UsageError):
            core.submit(env.ctx, None, "m", kernel="alice/nb", version=bad_version)
    for bad_kernel in ("nb", "a b/c", "a/", "/b"):
        with pytest.raises(UsageError) as e:
            core.submit(env.ctx, None, "m", kernel=bad_kernel, version=1)
        assert "owner/notebook" in e.value.message + e.value.fix


def test_cut_short_replies_and_value_errors_are_not_definite():
    import json

    from compkeeper.adapter import _translate

    for err in (ValueError("bad"), json.JSONDecodeError("Expecting value", "", 0)):
        assert not _translate(err, None).definite  # Kaggle may have processed the submit
    assert _translate(Exception("x"), 422).definite  # only HTTP 4xx is definite
