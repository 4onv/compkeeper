"""The per-user layer: user.toml, ck.toml and flags, with the strictest limit winning where it should."""

import json
import os
from pathlib import Path

import pytest

from compkeeper import core, userconf
from compkeeper.cli import main
from compkeeper.config import load
from compkeeper.errors import LimitError, UsageError


def user_toml(text: str) -> Path:
    path = Path(os.environ["CK_USER_CONFIG"])
    path.write_text(text, encoding="utf-8")
    return path


def add_to_ck(env, text: str) -> None:
    toml = env.root / "ck.toml"
    toml.write_text(toml.read_text(encoding="utf-8") + "\n" + text, encoding="utf-8")


def test_layers_flag_over_ck_toml_over_user_toml_over_default(env):
    user_toml('display_tz = "Asia/Tokyo"\n[watch]\nquiet_hours = "22:00-06:00"\ninterval = "15m"\n')
    cfg = load(env.root)
    assert cfg.settings["display_tz"] == ("UTC", "ck.toml")  # ck.toml's own display_tz line wins
    assert cfg.settings["watch.quiet_hours"] == ("22:00-06:00", "user.toml")
    assert cfg.get("watch.interval") == 900 and cfg.settings["kernels.fetch_max_mb"] == (200, "default")
    assert load(env.root, {"display_tz": "local"}).display_tz == "local"  # --tz for one run


def test_strictest_quota_reserve_and_daily_cap_win(env):
    user_toml("[quota]\nreserve_gpu_h = 3\n[account]\ndaily_submissions = 4\n")
    add_to_ck(env, "[quota]\nreserve_gpu_h = 1\n")
    cfg = load(env.root)
    assert cfg.settings["quota.reserve_gpu_h"] == (3.0, "user.toml")  # ck.toml can raise it, not lower it
    add_to_ck(env, "[account]\ndaily_submissions = 2\n")
    assert load(env.root).settings["account.daily_submissions"] == (2, "ck.toml")


def test_your_own_daily_cap_stops_submits_below_the_team_limit(env):
    env.cfg.settings = userconf.resolve({}, userconf.UserConfig(Path("u"), True, {"account.daily_submissions": 2}))
    env.fake.seed_submission(env.clock["t"], "a")
    env.fake.seed_submission(env.clock["t"], "b")
    st = core.status(env.ctx)
    assert st["slots_usable_now"] == 0 and env.ctx.store.get_state("state")["slots"]["bound_by"] == "you"
    with pytest.raises(LimitError) as e:
        core.submit(env.ctx, env.csv(), "m", confirm=True)
    assert e.value.id == "limit.yours" and "daily_submissions" in e.value.fix and env.fake.sent == []


def test_account_settings_belong_in_user_toml_and_typos_are_named(env):
    add_to_ck(env, "[account]\ngpu_sessions = 3\n")
    with pytest.raises(UsageError) as e:
        load(env.root)
    assert "belongs in user.toml" in e.value.message and e.value.id == "config.bad"
    user_toml("[watch]\nquiet_hour = '23:00-07:00'\n")
    with pytest.raises(UsageError) as e:
        userconf.load_user()
    assert "unknown setting: quiet_hour" in e.value.message and "quiet_hours" in e.value.fix
    for bad in ('quiet_hours = "late"', 'notify = ["everything"]', "interval = true", 'webhook = "http://x"'):
        user_toml(f"[watch]\n{bad}\n")
        with pytest.raises(UsageError):
            userconf.load_user()


def test_quiet_hours_and_notify_groups():
    assert userconf.in_quiet_hours("23:00-07:00", 23 * 60 + 30) and userconf.in_quiet_hours("23:00-07:00", 60)
    assert not userconf.in_quiet_hours("23:00-07:00", 12 * 60) and not userconf.in_quiet_hours("", 60)
    assert userconf.in_quiet_hours("01:00-05:00", 120) and not userconf.in_quiet_hours("01:00-05:00", 300)
    assert userconf.wants(["kernel"], "kernel.error") and not userconf.wants(["kernel.error"], "kernel.queued")
    assert userconf.wants(["all"], "quota.low") and userconf.wants(userconf.DEFAULT_NOTIFY, "submission.scored")
    session = userconf.read_tables({"account": {"session_hours": {"tpu": 8}}}, "user.toml", "user")
    assert session == {"account.session_hours_tpu": 8.0}


def test_ck_config_shows_every_value_with_its_source_and_hides_the_webhook(env, capsys):
    user_toml('[watch]\nwebhook = "https://discord.com/api/webhooks/1/SECRET"\n[quota]\nreserve_gpu_h = 2\n')
    assert main(["--dir", str(env.root), "config"], adapter=env.fake) == 0
    out = capsys.readouterr().out
    assert "SECRET" not in out and "quota.reserve_gpu_h" in out and "(user.toml)" in out
    assert "account.phone_verified" in out and "unknown" in out
    assert main(["--dir", str(env.root), "--json", "config"], adapter=env.fake) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["unknown"] == ["account.phone_verified"] and not d["user_toml"].endswith("ck.toml")


def test_ck_json_env_var_turns_on_json(env, capsys, monkeypatch):
    monkeypatch.setenv("CK_JSON", "1")
    assert main(["--dir", str(env.root), "config"], adapter=env.fake) == 0
    assert json.loads(capsys.readouterr().out)["command"] == "config"


def test_ck_offline_refuses_kaggle_calls_but_saved_state_still_answers(env, capsys, monkeypatch):
    from compkeeper import monitor

    monitor.check(env.ctx)  # a saved state from an earlier check
    monkeypatch.setenv("CK_OFFLINE", "1")
    assert main(["--dir", str(env.root), "--json", "status"]) == 5
    assert json.loads(capsys.readouterr().out)["error"]["id"] == "offline"
    assert main(["--dir", str(env.root), "--json", "watch", "--state", "--max-age", "999999999"]) == 0
    assert json.loads(capsys.readouterr().out)["checked_now"] is False
