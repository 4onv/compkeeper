from pathlib import Path

import pytest

from compkeeper import core
from compkeeper.adapter import Sample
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
    assert out["ok"] and "no sample submission" in out["notes"][0]


def test_sample_is_downloaded_once_and_cached(env):
    calls = []
    real = env.fake.sample
    env.fake.sample = lambda slug, name: calls.append(1) or real(slug, name)
    core.check_file(env.ctx, env.csv())
    core.check_file(env.ctx, env.csv())
    assert len(calls) == 1


def test_file_for_a_code_competition_is_refused(env):
    env.fake.code_only = True
    out = core.check_file(env.ctx, env.csv())
    assert not out["ok"] and "code competition" in out["problems"][0] and "-k" in out["fix"]


def test_columns_are_compared_as_sets_ignoring_case(env):
    assert core.check_file(env.ctx, env.csv(text="LABEL,Id\n0,1\n1,2\n0,3\n"))["ok"]


def test_only_the_sample_file_type_is_allowed(env):
    (env.root / "p.txt").write_text("id,label\n1,0\n2,1\n3,0\n")
    out = core.check_file(env.ctx, "p.txt")
    assert not out["ok"] and ".csv" in out["problems"][0]
    env.fake.sample_value = None  # no sample: .csv/.zip/.gz/.parquet are allowed, .txt is not
    assert not core.check_file(env.ctx, "p.txt", refresh=True)["ok"]
    (env.root / "p.zip").write_bytes(b"PK")
    assert core.check_file(env.ctx, "p.zip")["ok"]


def test_huge_cells_and_big_files_are_counted_without_error(env):
    big = "x" * 300_000
    assert core.check_file(env.ctx, env.csv(text=f"id,label\n1,{big}\n2,1\n3,0\n"))["ok"]


def test_sample_can_be_refreshed(env):
    core.check_file(env.ctx, env.csv())
    env.fake.sample_value = Sample(["id", "label"], 4)  # the host changed the sample file
    assert core.check_file(env.ctx, env.csv())["ok"]  # cached copy still says 3 rows
    out = core.check_file(env.ctx, env.csv(), refresh=True)
    assert not out["ok"] and "--refresh" in out["fix"]


def test_credentials_files_and_outside_files_are_refused(env, tmp_path_factory):
    for name in (Path.home() / ".kaggle" / "kaggle.json", env.root / "kaggle.json", env.root / "access_token"):
        out = core.check_file(env.ctx, str(name))
        assert not out["ok"] and "credentials" in out["problems"][0], name
    outside = tmp_path_factory.mktemp("elsewhere") / "p.csv"
    outside.write_text("id,label\n1,0\n2,1\n3,0\n")
    out = core.check_file(env.ctx, str(outside))
    assert not out["ok"] and "outside the project" in out["problems"][0]
    assert "--allow-outside" not in out["fix"]  # agents are never offered the override
    assert core.check_file(env.ctx, str(outside), from_cli=True, allow_outside=True)["ok"]
    assert "--allow-outside" in core.check_file(env.ctx, str(outside), from_cli=True)["fix"]
    with pytest.raises(UsageError):
        core.submit(env.ctx, str(outside), "m", confirm=True)  # MCP-style call: no override possible
    assert env.fake.sent == []


def test_relative_paths_for_agents_and_queues_use_the_project_folder_not_cwd(env, tmp_path_factory, monkeypatch):
    env.csv("p.csv")
    elsewhere = tmp_path_factory.mktemp("cwd")
    (elsewhere / "p.csv").write_text("id,label\n9,9\n9,9\n9,9\n")
    monkeypatch.chdir(elsewhere)
    assert core.check_file(env.ctx, "p.csv")["path"] == str((env.root / "p.csv").resolve())
    assert core.check_file(env.ctx, "p.csv", from_cli=True)["path"] == str((elsewhere / "p.csv").resolve())
