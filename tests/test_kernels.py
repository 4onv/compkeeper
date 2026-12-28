"""`ck kernels`: tracking notebook runs on a fake Kaggle, fetching and scanning when they end. Never cancels."""

import json
from datetime import timedelta
from pathlib import Path

import pytest

from compkeeper import kernels, scan
from compkeeper.adapter import KernelInfo
from compkeeper.cli import main
from compkeeper.errors import UsageError

HF = "hf_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7"


def log(*lines, start=0.0, step=60.0):
    return json.dumps(
        [{"stream_name": "stdout", "time": start + i * step, "data": ln + "\n"} for i, ln in enumerate(lines)]
    )


def test_refs_from_names_versions_and_links():
    assert kernels.parse_ref("Alice/My-NB") == ("alice/my-nb", None)
    assert kernels.parse_ref("alice/my-nb/v3") == ("alice/my-nb", 3)
    assert kernels.parse_ref("https://www.kaggle.com/code/alice/my-nb/versions/7") == ("alice/my-nb", 7)
    with pytest.raises(UsageError):
        kernels.parse_ref("not a notebook")


def test_a_run_goes_queued_running_complete_and_is_fetched_once(env):
    run = env.fake.add_run("alice/train", 4, "queued")
    assert kernels.track(env.ctx, "alice/train")["version"] == 4
    types = [a["type"] for a in kernels.check(env.ctx)["alerts"]]
    assert types == ["kernel.queued"]
    run.status = "running"
    env.advance(minutes=30)
    assert [a["type"] for a in kernels.check(env.ctx)["alerts"]] == ["kernel.running"]
    run.status, run.log = "complete", log("epoch 1", "epoch 2", "done", step=1800)
    run.files = {"submission.csv": b"id,label\n1,0\n", "model.bin": b"\0" * 10, "../evil.csv": b"x"}
    env.advance(hours=1)
    alerts = kernels.check(env.ctx)["alerts"]
    assert [a["type"] for a in alerts] == ["kernel.complete"] and "1h 00m" in alerts[0]["text"]
    folder = env.root / ".ck" / "kernels" / "alice__train" / "v4"
    assert (folder / "submission.csv").read_bytes() == b"id,label\n1,0\n"
    assert not (folder / "model.bin").exists() and not (env.root / ".ck" / "kernels" / "evil.csv").exists()
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert {s["why"] for s in manifest["skipped"]} == {"not in [kernels] fetch", "unsafe path"}
    calls = len(env.fake.calls)
    assert kernels.check(env.ctx)["alerts"] == [] and len(env.fake.calls) == calls  # ended: no more Kaggle calls
    k = kernels.listing(env.ctx, live=False)["kernels"][0]
    assert (k["status"], k["runtime_s"]) == ("complete", 3600)
    assert Path(k["fetched_dir"]) == Path(".ck/kernels/alice__train/v4")


def test_failed_run_alert_has_the_reason_and_the_last_lines_with_secrets_masked(env):
    run = env.fake.add_run("alice/train", 2, "running")
    kernels.track(env.ctx, "alice/train/v2")
    kernels.check(env.ctx)
    run.status, run.failure = "error", "Notebook Threw Exception"
    run.log = log("loading", f"token={HF}", "Traceback (most recent call last):", "RuntimeError: CUDA out of memory")
    alerts = kernels.check(env.ctx)["alerts"]
    by_type = {a["type"]: a for a in alerts}
    assert set(by_type) == {"kernel.error", "kernel.secret"}
    err = by_type["kernel.error"]
    assert "Notebook Threw Exception" in err["text"] and err["last_lines"][-1].startswith("RuntimeError")
    assert HF not in json.dumps(alerts) and "hf_A1..Q7" not in json.dumps(alerts)
    saved = (env.root / ".ck" / "kernels" / "alice__train" / "v2" / "log.txt").read_text(encoding="utf-8")
    assert HF not in saved and scan.mask(HF) in saved
    assert HF not in json.dumps(kernels.history(env.ctx, "alice/train"))


def test_long_queue_alert_says_ck_never_cancels(env):
    env.fake.add_run("alice/train", 1, "queued")
    kernels.track(env.ctx, "alice/train/v1")
    kernels.check(env.ctx)
    env.advance(hours=7)
    alerts = kernels.check(env.ctx)["alerts"]
    assert [a["type"] for a in alerts] == ["kernel.queued_long"] and "never cancels" in alerts[0]["text"]
    env.advance(hours=1)
    assert kernels.check(env.ctx)["alerts"] == []  # said once


def test_discovery_adds_your_recent_runs_at_most_every_30_minutes(env):
    t = env.clock["t"]
    env.fake.mine = [
        KernelInfo("alice/fresh", "Fresh", 3, t - timedelta(hours=2), "gpu"),
        KernelInfo("alice/old", "Old", 9, t - timedelta(days=3), "cpu"),
        KernelInfo("alice/listed", "Listed", 0, t - timedelta(hours=1), "cpu"),  # like Kaggle's list: no version
    ]
    env.fake.add_run("alice/listed", 6, "queued")
    env.fake.add_run("alice/fresh", 3, "running")
    assert kernels.check(env.ctx)["discovered"] == ["alice/fresh/v3", "alice/listed/v6"]
    n = env.fake.calls.count("my_kernels")
    kernels.check(env.ctx)
    assert env.fake.calls.count("my_kernels") == n
    env.advance(minutes=31)
    kernels.check(env.ctx)
    assert env.fake.calls.count("my_kernels") == n + 1


def test_session_cap_is_learned_from_kaggles_message(env):
    run = env.fake.add_run("alice/train", 5, "queued")
    kernels.track(env.ctx, "alice/train/v5")
    kernels.check(env.ctx)
    run.status, run.failure = "error", "Kernel push error: Maximum batch GPU session count of 2 reached"
    kernels.check(env.ctx)
    assert env.ctx.store.get_state("learned.gpu_sessions") == 2


def test_old_fetched_versions_are_pruned(env):
    env.cfg.settings["kernels.keep_versions"] = (2, "test")
    for v in (1, 2, 3):
        env.fake.add_run("alice/train", v, "complete", log=log("ok"))
        kernels.fetch(env.ctx, f"alice/train/v{v}")
    base = env.root / ".ck" / "kernels" / "alice__train"
    assert sorted(p.name for p in base.iterdir()) == ["v2", "v3"]
    assert len(kernels.history(env.ctx, "alice/train")["versions"]) == 3  # history keeps every row


def test_fetch_refuses_a_run_that_has_not_ended(env):
    env.fake.add_run("alice/train", 1, "running")
    with pytest.raises(UsageError) as e:
        kernels.fetch(env.ctx, "alice/train/v1")
    assert e.value.id == "notebook.not_finished"


def test_kernels_never_cancel_delete_or_push():
    text = (kernels.__file__ and open(kernels.__file__, encoding="utf-8").read()).lower()
    for word in ("kernels_push", "cancel_kernel", "delete_kernel", "kernel_push", "cancel_session"):
        assert word not in text


def test_cli_kernels_track_and_list(env, capsys):
    env.fake.add_run("alice/train", 2, "running")
    assert main(["--dir", str(env.root), "kernels", "track", "alice/train"], adapter=env.fake) == 0
    assert "Tracking alice/train v2" in capsys.readouterr().out
    assert main(["--dir", str(env.root), "--json", "kernels"], adapter=env.fake) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["kernels"][0]["status"] == "running" and d["alerts"][0]["type"] == "kernel.running"
    assert main(["--dir", str(env.root), "kernels", "fetch"], adapter=env.fake) == 2


def test_scan_reads_plain_text_and_json_lines_and_masks_many_kinds():
    text, runtime = scan.decode_log('{"stream_name":"stdout","time":5.5,"data":"a\\n"}\n,{"time":9,"data":"b\\n"}')
    assert (text, runtime) == ("a\nb\n", 9.0)
    assert scan.decode_log("just text")[0] == "just text"
    keys = [
        "KGAT_" + "a" * 24,
        "sk-ant-" + "b" * 30,
        "ghp_" + "c" * 36,
        "AKIA" + "D" * 16,
        "https://discord.com/api/webhooks/1/abc",
    ]
    red = scan.redact(" ".join(keys))
    assert all(k not in red for k in keys)
    assert [e["kind"] for e in scan.find_errors("ok\nKilled\nValueError: bad\n")] == ["killed", "exception"]
