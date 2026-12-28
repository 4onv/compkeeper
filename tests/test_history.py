from compkeeper import core


def set_lb(env, mine, others):
    env.fake.lb = sorted([(f"T{i}", s) for i, s in enumerate(others)] + [("You", mine)], key=lambda r: -r[1])


def test_snapshot_history_gaps_and_same_minute_noop(env):
    env.fake.seed_submission(env.clock["t"], "x")  # lets ck learn the team name "You"
    set_lb(env, 0.70, [0.9, 0.8, 0.75, 0.6])
    first = core.lb_snap(env.ctx)
    assert first["new_snapshot"] and first["your_rank"] == 4
    assert core.lb_snap(env.ctx)["new_snapshot"] is False  # same minute
    env.advance(hours=1)
    set_lb(env, 0.78, [0.9, 0.8, 0.75, 0.6])
    core.lb_snap(env.ctx)
    h = core.lb_history(env.ctx, top=3)["snapshots"]
    assert [s["your_rank"] for s in h] == [4, 3]
    assert h[0]["gap_to_top1"] == 0.2 and h[1]["gap_to_top1"] == 0.12
    assert h[1]["topn_score"] == 0.78


def test_history_survives_restart(env):
    env.fake.seed_submission(env.clock["t"], "x")
    set_lb(env, 0.7, [0.9])
    core.lb_snap(env.ctx)
    env.open()
    assert len(core.lb_history(env.ctx)["snapshots"]) == 1


def test_ties_share_a_rank():
    from compkeeper.adapter import rank_rows

    assert [r.rank for r in rank_rows([("a", 0.9), ("b", 0.8), ("c", 0.8), ("d", 0.7)])] == [1, 2, 2, 4]


def test_sync_logs_each_score_once_across_restarts(env):
    env.fake.seed_submission(env.clock["t"], "done", status="complete", score=0.5)
    env.fake.seed_submission(env.clock["t"], "waiting", status="pending", score=None)
    assert core.subs(env.ctx, sync=True)["new_events"] == 1
    env.open()
    assert core.subs(env.ctx, sync=True)["new_events"] == 0


def test_status_reports_slots_pending_and_quota(env):
    from compkeeper.adapter import Quota

    env.fake.quota_value = Quota(5.0, 30.0, 1.0, 20.0, env.clock["t"])
    env.fake.seed_submission(env.clock["t"], "p", status="pending", score=None)
    s = core.status(env.ctx)
    assert s["used_today"] == 1 and s["daily_limit"] == 5 and s["pending_scores"] == 1
    assert s["quota"]["gpu_left_hours"] == 25.0 and s["slots_usable_now"] == 4


def test_log_shows_who_what_result(env):
    core.submit(env.ctx, env.csv(), "first try", by="agent-x", confirm=True)
    entry = core.log(env.ctx)["events"][0]
    assert entry["by"] == "agent-x" and entry["message"] == "first try" and entry["result"] == "sent"


def test_export_writes_every_table(env, tmp_path):
    core.submit(env.ctx, env.csv(), "m", confirm=True)
    out = core.export(env.ctx, "csv", str(tmp_path / "out"))
    assert len(out["files"]) == len(core.TABLES) and out["rows"]["events"] == 1
    assert core.export(env.ctx, "json", str(tmp_path / "out"))["files"][0].endswith("ck-export.json")
