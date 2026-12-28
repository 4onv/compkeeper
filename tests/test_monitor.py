"""The monitor: one check over submissions, notebook runs, quota and deadlines; alerts once; quiet hours; the
cached state agents read without calling Kaggle."""

import json
from datetime import timedelta
from pathlib import Path

from compkeeper import monitor, userconf
from compkeeper.adapter import Quota
from compkeeper.cli import main
from compkeeper.lock import try_lock


def settings(env, **values):
    user = userconf.UserConfig(Path("u"), True, {k.replace("__", "."): v for k, v in values.items()})
    env.cfg.settings = userconf.resolve({}, user)


def pending(env, description="try"):
    env.fake.seed_submission(env.clock["t"], description, status="pending", score=None)
    return env.fake._subs[-1]


def types(alerts):
    return [a["type"] for a in alerts]


def test_one_check_covers_submissions_runs_quota_and_deadlines(env):
    env.fake.metric = "AUC"
    env.fake.deadline = env.clock["t"] + timedelta(hours=20)
    env.fake.quota_value = Quota(29, 30, 0, 20, env.clock["t"] + timedelta(days=3))
    run = env.fake.add_run("alice/train", 1, "running")
    env.ctx.store.db.execute(
        "INSERT INTO kernels (ref, version, how, tracked, accelerator, first_seen_utc, status, running_since_utc,"
        " updated_utc) VALUES ('alice/train', 1, 'track', 1, 'gpu', 'x', 'running', ?, 'x')",
        (env.clock["t"].isoformat().replace("+00:00", "Z"),),
    )
    sub = pending(env, "night run")
    first = monitor.check(env.ctx)
    assert set(types(first["alerts"])) == {"quota.low", "deadline"} and first["pending"] == 1
    assert "Pick your final submissions" in next(a for a in first["alerts"] if a["type"] == "deadline")["text"]
    sub.status, sub.public_score = "complete", 0.8
    run.status = "complete"
    second = monitor.check(env.ctx)
    assert set(types(second["alerts"])) == {"submission.scored", "kernel.complete"}
    assert monitor.check(env.ctx)["alerts"] == []  # nothing twice


def test_quota_is_read_at_most_every_30_minutes(env):
    env.fake.quota_value = Quota(1, 30, 0, 20, env.clock["t"] + timedelta(days=3))
    monitor.check(env.ctx)
    monitor.check(env.ctx)
    assert env.fake.calls.count("quota") == 1
    env.advance(minutes=31)
    monitor.check(env.ctx)
    assert env.fake.calls.count("quota") == 2


def test_notify_list_filters_and_quiet_hours_hold_then_send_one_digest(env, monkeypatch):
    real = monitor.in_zone
    monkeypatch.setattr(monitor, "in_zone", lambda dt, tz: real(dt, "UTC"))  # the test clock reads as UTC
    settings(env, watch__notify=["kernel.error"], watch__quiet_hours="11:00-13:00", watch__desktop=True)
    sent = []
    send = {"desktop": lambda text: sent.append(text) or True}
    alerts = [
        monitor.record_alert(env.ctx, "kernel.error", "v1", "Failed: alice/train v1."),
        monitor.record_alert(env.ctx, "kernel.running", "v2", "Running: alice/train v2"),
    ]
    held = monitor.deliver(env.ctx, alerts, **send)  # 12:00 UTC: quiet
    assert held == {"sent": 0, "held": 1, "quiet": True} and sent == []
    env.advance(hours=2)
    out = monitor.deliver(
        env.ctx, [monitor.record_alert(env.ctx, "kernel.error", "v3", "Failed: alice/train v3.")], **send
    )
    assert out["sent"] == 4 and len(sent) == 1
    assert sent[0].startswith("example-comp: While quiet hours were on (1):") and "v3" in sent[0]
    assert "Running" not in sent[0]
    assert monitor.deliver(env.ctx, [], **send)["sent"] == 0  # digest only once


def test_state_view_makes_no_kaggle_call_while_fresh_and_pages_alerts(env):
    for i in range(5):
        monitor.record_alert(env.ctx, "kernel.queued", f"k{i}", f"Queued: k{i}")
    first = monitor.view(env.ctx, limit=2)  # no cached state yet: one check
    assert first["checked_now"] and [a["text"] for a in first["alerts"]] == ["Queued: k3", "Queued: k4"]
    calls = len(env.fake.calls)
    env.advance(minutes=5)
    again = monitor.view(env.ctx, since=0, limit=2)
    assert len(env.fake.calls) == calls and not again["checked_now"] and again["fresh"]
    assert [a["text"] for a in again["alerts"]] == ["Queued: k0", "Queued: k1"] and again["more"]
    nxt = monitor.view(env.ctx, since=again["cursor"], limit=10)
    assert [a["text"] for a in nxt["alerts"]] == ["Queued: k2", "Queued: k3", "Queued: k4"] and not nxt["more"]
    assert monitor.view(env.ctx, since=nxt["cursor"])["alerts"] == []
    env.advance(minutes=20)
    assert monitor.view(env.ctx, since=nxt["cursor"])["checked_now"]  # older than 900 s: checks first
    assert len(json.dumps(monitor.view(env.ctx, limit=500))) < 20_000  # bounded


def test_allowed_now_says_why_not(env):
    env.fake.quota_value = Quota(30, 30, 0, 20, env.clock["t"] + timedelta(days=3))
    monitor.check(env.ctx)
    al = monitor.view(env.ctx)["allowed_now"]
    assert al["submit"]["ok"] and al["submit"]["usable"] == 5
    assert not al["push"]["gpu"]["ok"] and "GPU hours" in al["push"]["gpu"]["why_not"]
    assert al["push"]["tpu"]["ok"] and al["push"]["tpu"]["sessions_free"] == 1
    for _ in range(5):
        env.fake.seed_submission(env.clock["t"], "x")
    al = monitor.view(env.ctx, refresh=True)["allowed_now"]
    assert not al["submit"]["ok"] and al["submit"]["id"] == "limit.daily"
    env.ctx.store.put_state("learned.tpu_sessions", 0, "x")
    al = monitor.view(env.ctx)["allowed_now"]
    assert not al["push"]["tpu"]["ok"] and al["push"]["tpu"]["cap_from"] == "Kaggle's message"


def test_watch_stops_when_nothing_is_pending_and_no_run_is_active(env):
    run = env.fake.add_run("alice/train", 1, "running")
    from compkeeper import kernels

    kernels.track(env.ctx, "alice/train/v1")
    waits = []

    def sleep(s):
        waits.append(s)
        run.status = "complete"

    out = monitor.run(env.ctx, interval=60, sleep=sleep, quiet=True)
    assert out["checks"] == 2 and waits == [60] and "kernel.complete" in types(out["alerts"])


def test_only_one_watcher_per_folder(env, capsys):
    with try_lock(env.cfg.state_dir / "watch.lock") as got:
        assert got
        out = monitor.run(env.ctx, once=True)
        assert out["skipped"] and out["checks"] == 0
        assert main(["--dir", str(env.root), "--json", "watch"], adapter=env.fake) == 2
        assert json.loads(capsys.readouterr().out)["error"]["id"] == "usage.watch_running"


def test_cli_watch_state_matches_the_mcp_shape(env, capsys):
    assert main(["--dir", str(env.root), "--json", "watch", "--state"], adapter=env.fake) == 0
    d = json.loads(capsys.readouterr().out)
    assert {"allowed_now", "alerts", "cursor", "fresh", "slots"} <= set(d)
    assert main(["--dir", str(env.root), "watch", "--state"], adapter=env.fake) == 0
    assert "Submit now: yes" in capsys.readouterr().out


def test_alerts_logged_by_a_read_still_reach_the_notifier(env):
    """Review S1: an alert first logged by ck kernels / MCP monitor never reached the desktop or webhook."""
    from compkeeper import kernels

    settings(env, watch__desktop=True)
    sent = []
    send = {"desktop": lambda text: sent.append(text) or True}
    monitor.run(env.ctx, once=True, send=send)  # a first watch run sets the delivery cursor
    run = env.fake.add_run("alice/train", 1, "running")
    kernels.track(env.ctx, "alice/train/v1")
    kernels.check(env.ctx)
    run.status, run.log = "complete", ""
    assert "kernel.complete" in types(kernels.listing(env.ctx)["alerts"])  # a read logs it first
    monitor.run(env.ctx, once=True, send=send)
    assert len(sent) == 1 and "Finished: alice/train v1" in sent[0]
    monitor.run(env.ctx, once=True, send=send)
    assert len(sent) == 1  # once
    monitor.record_alert(env.ctx, "kernel.error", "x", "Failed: x")
    monitor.run(env.ctx, once=True, quiet=True, send=send)  # --quiet marks it delivered without sending
    monitor.run(env.ctx, once=True, send=send)
    assert len(sent) == 1


def test_a_submit_updates_the_saved_state_right_away(env):
    """Review S6: allowed_now reported the slots from before a submit for up to 15 minutes."""
    from compkeeper import core

    assert monitor.view(env.ctx)["slots"]["usable_now"] == 5
    core.submit(env.ctx, env.csv(), "m", confirm=True)
    saved = env.ctx.store.get_state("state")
    assert saved["slots"]["usable_now"] == 4 and saved["stale"]
    view = monitor.view(env.ctx)
    assert (
        view["checked_now"] and view["slots"]["usable_now"] == 4 and not env.ctx.store.get_state("state").get("stale")
    )


def test_quiet_hours_use_the_computers_clock_not_display_tz(env, monkeypatch):
    """Review S8: with the default display_tz (UTC) a US user's quiet window was shifted by hours."""
    seen = {}
    real = monitor.in_zone

    def spy(dt, tz):
        seen["tz"] = tz
        return real(dt, "UTC")

    monkeypatch.setattr(monitor, "in_zone", spy)
    settings(env, watch__quiet_hours="11:00-13:00")
    monitor.deliver(env.ctx, [])
    assert seen["tz"] == "local"
