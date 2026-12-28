"""`ck quota`: hours left after what running sessions hold and your reserve, the reset, this week's pace."""

import json
from datetime import timedelta
from types import SimpleNamespace as NS

from compkeeper import core, render, userconf
from compkeeper.adapter import KaggleAdapter, Quota
from compkeeper.cli import main


def test_left_takes_off_held_hours_and_usable_takes_off_your_reserve(env):
    env.fake.quota_value = Quota(20, 30, 2, 20, env.clock["t"] + timedelta(days=2), gpu_reserved_h=1.5)
    env.cfg.settings = userconf.resolve({}, userconf.UserConfig(env.root, True, {"quota.reserve_gpu_h": 3.0}))
    d = core.quota(env.ctx)
    g = d["gpu"]
    assert (g["left_hours"], g["usable_hours"], g["low"]) == (8.5, 5.5, False)
    assert d["seconds_to_refresh"] == 2 * 86400 and d["tpu"]["left_hours"] == 18
    text = render.quota(d, "UTC")
    assert "1.5h held by running or queued sessions" in text and "5.5h usable" in text and "in 2d 00h" in text


def test_pace_burn_by_notebook_and_low_alert(env):
    refresh = env.clock["t"] + timedelta(days=1)  # 6 of 7 days gone
    env.fake.quota_value = Quota(29, 30, 0, 20, refresh)
    now = core.iso(env.clock["t"])
    env.ctx.store.db.execute(
        "INSERT INTO kernels (ref, version, how, accelerator, first_seen_utc, ended_utc, status, runtime_s,"
        " updated_utc) VALUES ('alice/train', 3, 'track', 'gpu', ?, ?, 'complete', 18000, ?)",
        (now, now, now),
    )
    d = core.quota(env.ctx)
    assert d["gpu"]["low"] and d["gpu"]["by_notebook"] == [{"ref": "alice/train", "hours": 5.0}]
    assert d["gpu"]["runs_out_before_reset"]  # 1h left at 0.2h used per hour lasts 5h; the reset is in 24h
    assert not d["tpu"]["runs_out_before_reset"]  # nothing used, nothing to project
    text = render.quota(d, "UTC")
    assert "LOW" in text and "runs out in about 5h" in text


def test_no_quota_from_kaggle_is_not_an_error(env, capsys):
    assert main(["--dir", str(env.root), "--json", "quota"], adapter=env.fake) == 0
    assert json.loads(capsys.readouterr().out)["available"] is False


def test_real_adapter_reads_held_and_minimum_hours_as_timedeltas(monkeypatch):
    """Durations come from the SDK as timedelta; ck never parses the JSON duration strings itself."""
    gpu = NS(
        time_used=timedelta(hours=7),
        total_time_allowed=timedelta(hours=30),
        time_reserved=timedelta(minutes=90),
        minimum_time_allowed=timedelta(hours=30),
        is_pay_to_scale_enabled=False,
    )
    resp = NS(gpu_quota=gpu, tpu_quota=None, quota_refresh_time=None)
    a = KaggleAdapter(min_interval=0)
    a._api = NS(quota_view=lambda: resp)
    q = a.quota()
    assert (q.gpu_used_h, q.gpu_total_h, q.gpu_reserved_h, q.gpu_min_h, q.tpu_total_h) == (7, 30, 1.5, 30, 0)


def test_quota_read_before_any_state_still_reaches_the_monitor(env):
    from compkeeper import monitor

    env.fake.quota_value = Quota(5, 30, 0, 20, env.clock["t"] + timedelta(days=2))
    core.quota(env.ctx)  # no saved state yet
    view = monitor.view(env.ctx)
    assert view["quota"]["gpu_left_hours"] == 25 and view["allowed_now"]["push"]["gpu"]["hours_usable"] == 25
