"""`ck doctor`: every check has a status and a fix; it works without a ck.toml; --save never overwrites."""

import json
import os
from pathlib import Path

from compkeeper.cli import main
from compkeeper.errors import AuthError


def checks(capsys):
    d = json.loads(capsys.readouterr().out)
    return d, {c["check"]: c for c in d["checks"]}


def test_doctor_in_a_project(env, capsys):
    assert main(["--dir", str(env.root), "--json", "doctor"], adapter=env.fake) == 0
    d, c = checks(capsys)
    assert c["login"]["status"] == "ok" and c["joined"]["status"] == "ok" and c["ck.toml"]["status"] == "ok"
    assert c["service"]["status"] == "warn" and c["service"]["fix"] == "ck service install"
    assert c["user.toml"]["fix"] == "ck doctor --save" and "00:00 UTC" in c["clock"]["detail"]
    assert all(x["status"] == "ok" or x["fix"] for x in d["checks"])


def test_not_joined_and_bad_login_fail_with_their_fix(env, capsys):
    env.fake.joined = False
    assert main(["--dir", str(env.root), "--json", "doctor"], adapter=env.fake) == 1
    _, c = checks(capsys)
    assert c["joined"]["status"] == "fail" and "/rules" in c["joined"]["fix"]

    def refuse(slug):
        raise AuthError("Kaggle rejected the login.", "Run kaggle auth login.")

    env.fake.comp_info = refuse
    assert main(["--dir", str(env.root), "--json", "doctor"], adapter=env.fake) == 1
    _, c = checks(capsys)
    assert c["login"]["status"] == "fail" and c["login"]["fix"] == "Run kaggle auth login."


def test_doctor_without_a_project_and_save_never_overwrites(tmp_path, capsys):
    assert main(["--dir", str(tmp_path), "--json", "doctor", "--save"]) == 0
    d, c = checks(capsys)
    assert c["ck.toml"]["fix"] == "ck init <competition>" and d["saved"]
    path = Path(os.environ["CK_USER_CONFIG"])
    path.write_text("# mine\n", encoding="utf-8")
    assert main(["--dir", str(tmp_path), "--json", "doctor", "--save"]) == 0
    assert checks(capsys)[0]["saved"] is None and path.read_text(encoding="utf-8") == "# mine\n"
    assert main(["--dir", str(tmp_path), "doctor"]) == 0
    assert "fix: ck init <competition>" in capsys.readouterr().out
