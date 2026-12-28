"""Stable error ids: agents branch on error.id, so every id used is listed, and each error carries a fix."""

import json
import re
from pathlib import Path

from compkeeper.cli import main
from compkeeper.errors import IDS, ApiError, LimitError

SRC = Path(__file__).resolve().parents[1] / "src" / "compkeeper"


def test_every_error_id_used_in_the_code_is_listed():
    used = set()
    for path in SRC.glob("*.py"):
        used |= set(re.findall(r'\bid="([a-z_.]+)"', path.read_text(encoding="utf-8")))
    assert used and used <= set(IDS), used - set(IDS)
    for name in IDS:
        assert name.split(".")[0] in {"usage", "config", "file", "notebook", "submit", "auth", "limit", "api"} | {
            "offline",
            "service",
        }


def test_errors_carry_code_id_fix_and_extra_fields():
    d = ApiError("busy", "wait", True, 429, id="api.rate_limited", retry_after_s=60).to_dict()
    assert d == {
        "code": "api",
        "id": "api.rate_limited",
        "exit": 5,
        "message": "busy",
        "fix": "wait",
        "retry_after_s": 60,
    }
    assert LimitError("x").to_dict()["id"] == "limit"  # a class default when no finer id applies


def test_json_errors_from_the_cli_have_the_id(env, capsys):
    for _ in range(5):
        env.fake.seed_submission(env.clock["t"], "x")
    assert main(["--dir", str(env.root), "--json", "submit", env.csv(), "-m", "m", "--yes"], adapter=env.fake) == 4
    err = json.loads(capsys.readouterr().out)["error"]
    assert err["id"] == "limit.daily" and err["retry_after_s"] > 0 and err["fix"]


def test_no_config_has_its_own_id(tmp_path, capsys):
    assert main(["--dir", str(tmp_path), "--json", "status"]) == 2
    assert json.loads(capsys.readouterr().out)["error"]["id"] == "usage.no_config"
