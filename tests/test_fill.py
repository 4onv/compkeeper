import pytest

from compkeeper import core
from compkeeper import queue as q
from compkeeper.errors import UsageError


def write_queue(env, text):
    (env.root / "fill_queue.txt").write_text(text, encoding="utf-8")


def test_dry_run_is_default_and_sends_nothing(env):
    env.csv("a.csv")
    write_queue(env, "# comment\n\na.csv | A\n")
    out = core.fill(env.ctx)
    assert out["dry_run"] and out["planned"] == 1 and out["sent"] == 0 and env.fake.sent == []


def test_fill_uses_only_free_slots_and_keeps_reserve(make_env):
    env = make_env(reserve=1)
    for n in "abcdef":
        env.csv(f"{n}.csv")
    write_queue(env, "\n".join(f"{n}.csv | {n}" for n in "abcdef"))
    for i in range(2):
        env.fake.seed_submission(env.clock["t"], f"old{i}")
    out = core.fill(env.ctx, confirm=True)
    assert out["sent"] == 2  # 5 - 2 used - 1 reserve
    assert len(env.fake.sent) == 2


def test_normal_lines_send_content_once_daily_lines_repeat_each_utc_day(env):
    env.csv("a.csv")
    env.csv("o.csv")
    write_queue(env, "daily a.csv | daily\no.csv | normal\n")
    core.fill(env.ctx, confirm=True)
    core.fill(env.ctx, confirm=True)
    assert len(env.fake.sent) == 2
    env.advance(days=1)
    core.fill(env.ctx, confirm=True)
    assert [s["message"] for s in env.fake.sent] == ["daily", "normal", "daily"]


def test_same_content_on_two_queue_lines_is_sent_once(env):
    env.csv("a.csv")
    (env.root / "copy.csv").write_text((env.root / "a.csv").read_text())
    write_queue(env, "a.csv | one\ncopy.csv | two\n")
    plan = core.fill(env.ctx)
    assert plan["planned"] == 1 and "same content as line 1" in plan["entries"][1]["reason"]
    core.fill(env.ctx, confirm=True)
    assert len(env.fake.sent) == 1


def test_submit_and_fill_share_one_idempotency_namespace(env):
    env.csv("a.csv")
    core.submit(env.ctx, "a.csv", "by hand", confirm=True)
    write_queue(env, "a.csv | from the queue\n")
    out = core.fill(env.ctx, confirm=True)
    assert out["sent"] == 0 and "sent before" in out["entries"][0]["reason"] and len(env.fake.sent) == 1


def test_fill_supports_code_competitions(env):
    write_queue(env, "-k alice/nb -v 3 | from notebook\n")
    core.fill(env.ctx, confirm=True)
    assert env.fake.sent[0]["kind"] == "code" and env.fake.sent[0]["version"] == 3


def test_fill_skips_missing_and_bad_files_with_reason(env):
    env.csv("bad.csv", text="id,wrong\n1,0\n2,0\n3,0\n")
    write_queue(env, "ghost.csv | x\nbad.csv | y\n")
    out = core.fill(env.ctx, confirm=True)
    reasons = [e["reason"] for e in out["entries"]]
    assert "File not found" in reasons[0] and "Columns differ" in reasons[1]
    assert env.fake.sent == []


def test_fill_stops_cleanly_when_slots_vanish(env):
    env.csv("a.csv")
    env.csv("b.csv")
    write_queue(env, "a.csv | A\nb.csv | B\n")
    real = env.fake.limits
    calls = {"n": 0}

    def limits(slug):  # someone else uses the last slots after the plan
        calls["n"] += 1
        if calls["n"] >= 2:
            for _ in range(5):
                env.fake.seed_submission(env.clock["t"], "other")
        return real(slug)

    env.fake.limits = limits
    out = core.fill(env.ctx, confirm=True)
    assert out["sent"] == 0 and env.fake.sent == []


def test_queue_parser_errors_name_the_fix():
    for bad in [
        "a.csv",
        "| msg",
        "-k nb -v 1 | m",
        "-k a/b | m",
        "-k a/b -v 0 | m",
        "-k a b/c -v 1 | m",
        "my file.csv | m",
    ]:
        with pytest.raises(UsageError) as e:
            q.parse_line(bad)
        assert e.value.fix
    e = q.parse_line("daily -k a/b -v 2 -f out.csv | m")
    assert e.daily and e.kernel == "a/b" and e.version == 2 and e.output_file == "out.csv"


def test_queue_files_are_found_in_the_project_folder_even_when_run_from_elsewhere(env, tmp_path_factory, monkeypatch):
    env.csv("a.csv")
    write_queue(env, "a.csv | A\n")
    elsewhere = tmp_path_factory.mktemp("cron-cwd")
    (elsewhere / "a.csv").write_text("id,label\n9,9\n9,9\n9,9\n")  # a different file with the same name
    monkeypatch.chdir(elsewhere)
    core.fill(env.ctx, confirm=True)
    assert env.fake.sent[0]["file"] == str((env.root / "a.csv").resolve())


def test_queue_cannot_point_outside_the_project(env, tmp_path_factory):
    outside = tmp_path_factory.mktemp("away") / "x.csv"
    outside.write_text("id,label\n1,0\n2,1\n3,0\n")
    write_queue(env, f"{outside} | sneaky\n")
    out = core.fill(env.ctx, confirm=True)
    assert "outside the project" in out["entries"][0]["reason"] and env.fake.sent == []


def test_hash_inside_a_message_is_kept(env):
    assert q.parse_line("a.csv | try #3 with lr=0.1").message == "try #3 with lr=0.1"
