"""`ck picks`: the best by the mean of repeat reads, a hedge that disagrees, and what to click."""

import json

import pytest

from compkeeper import cli, core, render
from compkeeper.errors import UsageError


def send(env, name, scores, text=None, **kw):
    """Submit one file (again for each extra score, like a repeat read) and give each read its score."""
    path = env.csv(name, text)
    for i, score in enumerate(scores):
        core.submit(env.ctx, path, name, confirm=True, again=i > 0, **kw)
        sub = env.fake._subs[-1]
        sub.status, sub.public_score = "complete", score
        env.advance(minutes=5)


@pytest.fixture
def higher(env):
    env.fake.metric = "AUC"
    env.fake.max_daily = 50
    return env


def test_best_is_judged_by_the_mean_of_repeat_reads(higher):
    send(higher, "lucky.csv", [0.95])
    send(higher, "steady.csv", [0.91, 0.93, 0.92])
    send(higher, "noisy.csv", [0.96, 0.88])  # mean 0.92, spread 0.08
    d = core.picks(higher.ctx)
    assert d["suggested"][0]["description"] == "lucky.csv"
    assert d["noise_band"] == 0.08
    steady = next(g for g in d["groups"] if g["description"] == "steady.csv")
    assert steady["reads"] == 3 and steady["mean"] == 0.92 and steady["spread"] == pytest.approx(0.02)


def test_hedge_is_the_near_best_that_disagrees_most(higher):
    send(higher, "best.csv", [0.90, 0.92], "id,label\n1,0.9\n2,0.1\n3,0.8\n")
    send(higher, "twin.csv", [0.905], "id,label\n1,0.88\n2,0.12\n3,0.8\n")
    send(higher, "other.csv", [0.90], "id,label\n1,0.2\n2,0.9\n3,0.3\n")
    send(higher, "far.csv", [0.70], "id,label\n1,0.0\n2,1.0\n3,0.0\n")  # disagrees most but is not near the best
    d = core.picks(higher.ctx)
    assert [s["description"] for s in d["suggested"]] == ["best.csv", "other.csv"]
    assert "differ most" in d["suggested"][1]["why"]


def test_hedge_falls_back_when_files_are_gone(higher):
    send(higher, "a.csv", [0.9])
    send(higher, "b.csv", [0.8])
    (higher.root / "a.csv").write_text("id,label\n1,changed\n2,1\n3,0\n", encoding="utf-8")  # no longer what was sent
    d = core.picks(higher.ctx)
    assert d["suggested"][1]["description"] == "b.csv" and "could not compare" in d["suggested"][1]["why"]


def test_lower_is_better_and_what_to_click(env):
    env.fake.metric = "Log Loss"
    send(env, "a.csv", [0.30])
    send(env, "b.csv", [0.25])
    d = core.picks(env.ctx)
    assert d["suggested"][0]["description"] == "b.csv"
    text = render.picks(d, "UTC")
    assert "https://www.kaggle.com/competitions/example-comp/submissions" in text and "Use for Final Score" in text


def test_already_selected_picks_need_no_clicks(higher):
    send(higher, "a.csv", [0.9])
    send(higher, "b.csv", [0.8])
    higher.fake.selected_refs = [s.ref for s in higher.fake._subs]
    d = core.picks(higher.ctx)
    assert d["already_selected"] and "Nothing to do" in render.picks(d, "UTC")


def test_unknown_direction_and_no_selection_competitions(env):
    env.fake.metric = "Host Defined Metric"  # a name that says nothing, and no leaderboard order to go by
    send(env, "a.csv", [0.5])
    with pytest.raises(UsageError) as e:
        core.picks(env.ctx)
    assert 'direction = "higher"' in e.value.fix
    env.cfg.profile = {"picks": 0}
    env.open()
    assert "no final selection" in core.picks(env.ctx)["note"]


def test_picks_count_comes_from_the_profile(higher, capsys):
    higher.cfg.profile = {"picks": 3}
    higher.open()
    for name, score in (("a.csv", 0.9), ("b.csv", 0.8), ("c.csv", 0.7), ("d.csv", 0.6)):
        send(higher, name, [score])
    assert len(core.picks(higher.ctx)["suggested"]) == 3
    toml = higher.root / "ck.toml"
    toml.write_text(toml.read_text(encoding="utf-8").replace("# picks = ", "picks = 3  # ", 1), encoding="utf-8")
    assert cli.main(["--dir", str(higher.root), "--json", "picks"], adapter=higher.fake) == 0
    assert json.loads(capsys.readouterr().out)["picks_allowed"] == 3


def test_after_the_deadline_picks_are_shown_as_locked(higher):
    from datetime import UTC, datetime

    send(higher, "a.csv", [0.9])
    higher.fake.deadline = datetime(2026, 1, 1, tzinfo=UTC)
    higher.open()
    d = core.picks(higher.ctx)
    assert d["ended"] and "no longer lets you change" in render.picks(d, "UTC")


def test_notebook_versions_sent_from_the_website_count_as_repeat_reads(higher):
    t = higher.clock["t"]
    for score in (0.80, 0.84):
        higher.fake.seed_submission(t, "Notebook Birds | Version 7", score=score)
    higher.fake.seed_submission(t, "Notebook Birds | Version 8", score=0.83)
    d = core.picks(higher.ctx)
    top = d["suggested"][0]
    assert top["description"] == "Notebook Birds | Version 8" and d["noise_band"] == pytest.approx(0.04)
    v7 = next(g for g in d["groups"] if g["description"] == "Notebook Birds | Version 7")
    assert v7["reads"] == 2 and v7["mean"] == pytest.approx(0.82)
