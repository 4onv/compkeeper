import pytest

from compkeeper import core
from compkeeper.errors import UsageError


def test_correct_file_passes(env):
    assert core.check_file(env.ctx, env.csv())["ok"] is True


def test_wrong_columns_refused(env):
    path = env.csv(text="id,pred\n1,0\n2,1\n3,0\n")
    out = core.check_file(env.ctx, path)
    assert not out["ok"] and "Columns differ" in out["problems"][0] and "ck check" in out["fix"]
    with pytest.raises(UsageError):
        core.submit(env.ctx, path, "m", confirm=True)
    assert env.fake.sent == []


def test_wrong_row_count_refused(env):
    out = core.check_file(env.ctx, env.csv(text="id,label\n1,0\n"))
    assert not out["ok"] and "Row count differs" in out["problems"][0]


def test_missing_and_empty_files_refused(env):
    assert not core.check_file(env.ctx, "nope.csv")["ok"]
    assert "empty" in core.check_file(env.ctx, env.csv(text=""))["problems"][0]


def test_no_sample_means_only_basic_check(env):
    env.fake.sample_value = None
    out = core.check_file(env.ctx, env.csv(text="anything\n1\n"))
    assert out["ok"] and "no sample_submission" in out["notes"][0]


def test_sample_is_downloaded_once_and_cached(env):
    calls = []
    real = env.fake.sample
    env.fake.sample = lambda slug: calls.append(1) or real(slug)
    core.check_file(env.ctx, env.csv())
    core.check_file(env.ctx, env.csv())
    assert len(calls) == 1


def test_code_competition_skips_file_check(env):
    env.fake.code_only = True
    out = core.check_file(env.ctx, env.csv(text="whatever\n"))
    assert out["ok"] and "Code competition" in out["notes"][0]
