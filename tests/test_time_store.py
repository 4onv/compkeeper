from datetime import UTC, datetime, timedelta

import pytest

from compkeeper import core
from compkeeper.errors import LimitError, UsageError
from compkeeper.store import MIGRATIONS, Store
from compkeeper.timeutil import next_reset


def test_reset_is_next_midnight_utc():
    t = datetime(2026, 3, 10, 23, 59, 59, tzinfo=UTC)
    assert next_reset(t) == datetime(2026, 3, 11, tzinfo=UTC)
    assert next_reset(datetime(2026, 3, 11, tzinfo=UTC)) == datetime(2026, 3, 12, tzinfo=UTC)


def test_count_resets_at_the_utc_day_boundary(env):
    env.clock["t"] = datetime(2026, 3, 10, 23, 58, tzinfo=UTC)
    for i in range(5):
        env.fake.seed_submission(env.clock["t"], f"s{i}")
    with pytest.raises(LimitError) as e:
        core.submit(env.ctx, env.csv(), "m", confirm=True)
    assert "00:00 UTC" in e.value.fix
    assert core.status(env.ctx)["seconds_to_reset"] == 120
    env.advance(minutes=3)  # now 00:01 UTC the next day
    assert core.status(env.ctx)["used_today"] == 0
    assert core.submit(env.ctx, env.csv(), "m", confirm=True)["result"] == "sent"


def test_new_database_gets_every_migration(tmp_path):
    s = Store(tmp_path / "s.db")
    assert s.version() == len(MIGRATIONS)
    names = {r[0] for r in s.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"schema_version", "lb_snapshot", "lb_row", "quota_snapshot", "events", "submit_keys"} <= names


def test_migrations_apply_in_order_and_keep_data(tmp_path, monkeypatch):
    s = Store(tmp_path / "s.db")
    s.add_event("2026-01-01T00:00:00Z", "x", "c", {"a": 1})
    s.close()
    monkeypatch.setattr(
        "compkeeper.store.MIGRATIONS", MIGRATIONS + [lambda db: db.execute("CREATE TABLE later (a INTEGER)")]
    )
    s2 = Store(tmp_path / "s.db")
    assert s2.version() == len(MIGRATIONS) + 1
    assert s2.db.execute("SELECT COUNT(*) FROM later").fetchone()[0] == 0
    assert len(s2.events()) == 1


def test_database_from_the_future_is_refused_with_a_fix(tmp_path):
    s = Store(tmp_path / "s.db")
    s.db.execute("INSERT INTO schema_version VALUES (99, 'x')")
    s.db.commit()
    s.close()
    with pytest.raises(UsageError) as e:
        Store(tmp_path / "s.db")
    assert "pip install -U compkeeper" in e.value.fix


def test_events_are_deduplicated(tmp_path):
    s = Store(tmp_path / "s.db")
    assert s.add_event("t", "score_seen", "c", {}, "k1") is True
    assert s.add_event("t", "score_seen", "c", {}, "k1") is False
    assert s.add_event("t", "score_seen", "c", {}, None) and s.add_event("t", "score_seen", "c", {}, None)
    assert len(s.events()) == 3


def test_utc_helpers_do_not_break_on_timezone_names():
    from compkeeper.timeutil import show

    t = datetime(2026, 3, 10, 12, 0, tzinfo=UTC)
    assert show(t, "Not/AZone").endswith("UTC")
    assert (t + timedelta(hours=1)).hour == 13
