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


def test_normal_lines_repeat_each_utc_day_once_lines_never(env):
    env.csv("a.csv")
    env.csv("o.csv")
    write_queue(env, "a.csv | daily\nonce o.csv | special\n")
    core.fill(env.ctx, confirm=True)
    core.fill(env.ctx, confirm=True)
    assert len(env.fake.sent) == 2
    env.advance(days=1)
    core.fill(env.ctx, confirm=True)
    assert [s["message"] for s in env.fake.sent] == ["daily", "special", "daily"]


def test_fill_supports_code_competitions(env):
    write_queue(env, "-k alice/nb -v 3 | from notebook\n")
    core.fill(env.ctx, confirm=True)
    assert env.fake.sent[0]["kind"] == "code" and env.fake.sent[0]["version"] == 3


def test_fill_skips_missing_and_bad_files_with_reason(env):
    env.csv("bad.csv", text="id,wrong\n1,0\n2,0\n3,0\n")
    write_queue(env, "ghost.csv | x\nbad.csv | y\n")
    out = core.fill(env.ctx, confirm=True)
    reasons = [e["reason"] for e in out["entries"]]
    assert "file not found" in reasons[0] and "failed file check" in reasons[1]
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
    for bad in ["a.csv", "| msg", "-k nb -v 1 | m", "-k a/b | m", "my file.csv | m"]:
        with pytest.raises(UsageError) as e:
            q.parse_line(bad)
        assert e.value.fix
    e = q.parse_line("once -k a/b -v 2 -f out.csv | m")
    assert e.once and e.kernel == "a/b" and e.version == 2 and e.output_file == "out.csv"
