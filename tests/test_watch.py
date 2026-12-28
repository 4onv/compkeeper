"""`ck watch`: wait for submissions to score, report each result once, back off, stop cleanly."""

import json
from datetime import timedelta

import pytest

from compkeeper import adapter as adapter_mod
from compkeeper import cli, core, monitor
from compkeeper.config import load
from compkeeper.errors import ApiError, UsageError


def pending(env, description="try"):
    env.fake.seed_submission(env.clock["t"], description, status="pending", score=None)
    return env.fake._subs[-1]


def finish(sub, score=None, error=""):
    sub.status = "error" if error and score is None else "complete"
    sub.public_score, sub.error = score, error


def test_watch_reports_each_result_once_and_skips_old_ones(env):
    env.fake.metric = "AUC"
    env.fake.seed_submission(env.clock["t"] - timedelta(days=1), "old", score=0.6)
    first = core.watch_check(env.ctx)
    assert first["first_check"] and first["events"] == []  # results you already had are not news
    sub = pending(env)
    assert core.watch_check(env.ctx)["pending"] == 1
    finish(sub, 0.7)
    got = core.watch_check(env.ctx)
    assert [e["text"] for e in got["events"]] == ["Scored: 'try' public 0.7 (your new best; higher is better)"]
    assert core.watch_check(env.ctx)["events"] == []


def test_watch_reports_failures_and_private_rerun_replacements(env):
    core.watch_check(env.ctx)
    a, b = pending(env, "crashes"), pending(env, "rerun")
    finish(a, error="Notebook Threw Exception")
    finish(b, error="Replaced by Private Rerun")
    texts = [e["text"] for e in core.watch_check(env.ctx)["events"]]
    assert texts[0] == "Failed: 'crashes': Notebook Threw Exception"
    assert texts[1].startswith("Replaced by the private rerun: 'rerun'")


def test_new_best_follows_the_direction(env):
    env.fake.metric = "Mean Absolute Error"
    env.fake.seed_submission(env.clock["t"] - timedelta(days=1), "old", score=0.30)
    core.watch_check(env.ctx)
    worse, better = pending(env, "worse"), pending(env, "better")
    finish(worse, 0.40)
    finish(better, 0.20)
    events = core.watch_check(env.ctx)["events"]
    assert [e["new_best"] for e in events] == [False, True] and "lower is better" in events[1]["text"]


def test_watch_loop_waits_backs_off_and_ends_when_nothing_is_pending(env):
    core.watch_check(env.ctx)
    sub = pending(env)
    waits, reports = [], []

    def sleep(s):
        waits.append(s)
        if len(waits) == 3:
            finish(sub, 0.9)

    out = core.watch(env.ctx, interval=60, report=reports.append, sleep=sleep)
    assert waits == [90, 135, 202] and out["checks"] == 4 and out["pending"] == 0
    assert len(out["events"]) == 1 and reports[-1]["next_check_s"] is None


def test_watch_once_checks_one_time(env):
    pending(env)
    out = core.watch(env.ctx, once=True, sleep=lambda s: pytest.fail("--once must not wait"))
    assert out["checks"] == 1 and out["pending"] == 1


def test_watch_survives_rate_limits_and_stops_on_ctrl_c(env):
    pending(env)
    calls = {"n": 0}
    real = env.fake.submissions

    def flaky(slug, all_pages=False):
        calls["n"] += 1
        if calls["n"] == 2:
            raise ApiError("Kaggle says too many requests.", "Wait.", True, 429)
        return real(slug, all_pages)

    env.fake.submissions = flaky
    waits = []

    def sleep(s):
        waits.append(s)
        if len(waits) == 3:
            raise KeyboardInterrupt

    out = core.watch(env.ctx, interval=60, sleep=sleep)
    assert out["stopped"] and waits[1] == 180  # the 429 doubled the wait instead of ending the watch


def test_cli_watch_once_prints_and_posts_to_the_webhook_without_logging_it(env, monkeypatch, capsys):
    secret = "https://discord.com/api/webhooks/123/SECRET-TOKEN"
    toml = env.root / "ck.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8").replace("# webhook = ", f'webhook = "{secret}"  # ', 1), encoding="utf-8"
    )
    assert load(env.root).watch_webhook == secret
    env.fake.metric = "AUC"
    posted = []
    monkeypatch.setattr(monitor, "post_webhook", lambda url, text: posted.append((url, text)) or True)
    core.watch_check(env.ctx)
    finish(pending(env, "night run"), 0.8)
    assert cli.main(["--dir", str(env.root), "watch", "--once"], adapter=env.fake) == 0
    out = capsys.readouterr()
    assert "Scored: 'night run' public 0.8" in out.out and secret not in out.out + out.err
    assert posted == [(secret, "example-comp: Scored: 'night run' public 0.8 (your new best; higher is better)")]
    events = env.ctx.store.db.execute("SELECT data FROM events").fetchall()
    assert all(secret not in r["data"] for r in events)
    assert cli.main(["--dir", str(env.root), "--json", "watch", "--once"], adapter=env.fake) == 0
    assert json.loads(capsys.readouterr().out)["events"] == []


def test_watch_settings_are_checked(env):
    toml = env.root / "ck.toml"
    base = toml.read_text(encoding="utf-8")
    for bad, words in (
        ('webhook = "http://example.com/x"', "https://"),
        ('desktop = "yes"', "true or false"),
        ("sound = true", "unknown setting: sound"),
        ("reserve = 1", "inside the [watch] table"),
    ):
        toml.write_text(base.replace("desktop = false", bad, 1), encoding="utf-8")
        with pytest.raises(UsageError) as e:
            load(env.root)
        assert words in e.value.message


def test_webhook_refuses_plain_http_and_never_raises(monkeypatch):
    assert adapter_mod.post_webhook("http://hooks.example/x", "hi") is False

    def boom(*a, **k):
        raise OSError("network down")

    monkeypatch.setattr("urllib.request.urlopen", boom)
    assert adapter_mod.post_webhook("https://hooks.slack.com/services/x", "hi") is False


def test_desktop_message_is_never_pasted_into_a_script(monkeypatch):
    from compkeeper import notify

    seen = {}

    class FakePopen:
        def __init__(self, cmd, **kw):
            seen["cmd"] = cmd
            self.stdin = self

        def write(self, text):
            seen["stdin"] = text

        def close(self):
            pass

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd

    text = "'; Remove-Item -Recurse C:\\ #"
    monkeypatch.setattr(notify.subprocess, "Popen", FakePopen)
    monkeypatch.setattr(notify.subprocess, "run", fake_run)
    monkeypatch.setattr(notify.shutil, "which", lambda name: name)
    for platform in ("win32", "darwin", "linux"):
        seen.clear()
        monkeypatch.setattr(notify.sys, "platform", platform)
        assert notify.desktop(text)
        assert all(text not in part for part in seen["cmd"][:-1])  # only ever a separate argument or stdin
        assert seen.get("stdin") == text or seen["cmd"][-1] == text
