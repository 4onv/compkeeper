"""`ck recap`: slots, new results since the last recap, best so far, rank change, deadlines."""

import json
from datetime import UTC, datetime, timedelta

from compkeeper import cli, core, render


def test_first_recap_covers_the_last_day_then_only_whats_new(env):
    env.fake.metric = "AUC"
    env.fake.seed_submission(env.clock["t"] - timedelta(days=3), "old", score=0.9)
    env.fake.seed_submission(env.clock["t"] - timedelta(hours=2), "today", score=0.7)
    env.fake.seed_submission(env.clock["t"] - timedelta(hours=1), "slow", status="pending", score=None)
    first = core.recap(env.ctx)
    assert first["first_recap"] and [s["description"] for s in first["new_results"]] == ["today"]
    assert first["best"]["description"] == "old" and first["pending"] == 1
    env.advance(hours=20)  # 'slow' scores overnight; it was pending at the last recap, so it counts as new
    slow = env.fake._subs[-1]
    slow.status, slow.public_score = "complete", 0.95
    second = core.recap(env.ctx)
    assert [s["description"] for s in second["new_results"]] == ["slow"] and second["best"]["description"] == "slow"
    assert core.recap(env.ctx)["new_results"] == []


def test_best_so_far_is_direction_aware(env):
    env.fake.metric = "Root Mean Squared Error"
    for score in (0.5, 0.3, 0.4):
        env.fake.seed_submission(env.clock["t"] - timedelta(hours=1), f"s{score}", score=score)
    d = core.recap(env.ctx, snap=False)
    assert d["best"]["public_score"] == 0.3 and "lower is better" in render.recap(d, "UTC")


def test_rank_change_comes_from_saved_snapshots(env):
    env.fake.seed_submission(env.clock["t"], "x")
    env.fake.lb = [("A", 0.9), ("B", 0.8), ("You", 0.7)]
    assert core.recap(env.ctx)["rank_change"] is None  # nothing earlier to compare with
    env.advance(days=1)
    env.fake.lb = [("A", 0.9), ("You", 0.85), ("B", 0.8)]
    d = core.recap(env.ctx)
    assert d["rank"] == 2 and d["rank_change"] == 1 and "Rank: 2, up 1" in render.recap(d, "UTC")


def test_deadlines_count_down_and_ended_competitions_say_so(env):
    env.fake.deadline = env.clock["t"] + timedelta(days=9, hours=5)
    env.fake.merger_deadline = env.clock["t"] + timedelta(days=2, hours=1)
    text = render.recap(core.recap(env.ctx, snap=False), "UTC")
    assert (
        "Team merger deadline: " in text and "in 2d 01h" in text and "Final deadline: " in text and "in 9d 05h" in text
    )
    env.fake.deadline = datetime(2026, 1, 1, tzinfo=UTC)
    env.fake.merger_deadline = None
    env.open()  # a new command reads the competition again
    core.profile(env.ctx, refresh=True)
    assert "has ended" in render.recap(core.recap(env.ctx, snap=False), "UTC")


def test_cli_recap_json(env, capsys):
    assert cli.main(["--dir", str(env.root), "recap", "--json", "--no-snap"], adapter=env.fake) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["command"] == "recap" and d["slots_usable_now"] == 5 and d["first_recap"]
