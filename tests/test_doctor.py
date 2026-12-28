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


def test_a_different_ck_on_path_is_a_warning(monkeypatch):
    """Review N2: the ck on PATH can be another install, or one Windows Application Control blocks."""
    import importlib
    import subprocess

    from compkeeper import doctor

    real = importlib.reload(doctor)._path_ck  # the real function, not the conftest stub
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, "compkeeper 0.1.0", ""))
    assert real("C:/old/ck.exe")["status"] == "warn"
    monkeypatch.setattr(
        subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, f"compkeeper {doctor.__version__}", "")
    )
    assert real("C:/new/ck.exe")["status"] == "ok"


def test_doctor_in_a_demo_folder_says_so(tmp_path, capsys):
    assert main(["--dir", str(tmp_path), "init", "--demo", "--no-agents"]) == 0
    capsys.readouterr()
    assert main(["--dir", str(tmp_path), "--json", "doctor"]) == 0
    _, c = checks(capsys)
    assert "login" not in c and "demo" in c["demo"]["detail"].lower()


def test_demo_submits_say_they_went_to_the_invented_kaggle(tmp_path, capsys):
    assert main(["--dir", str(tmp_path), "init", "--demo", "--no-agents"]) == 0
    capsys.readouterr()
    argv = ["--dir", str(tmp_path), "submit", "-k", "alice/demo-notebook", "-v", "1", "-m", "t", "--yes"]
    assert main(argv) == 0
    assert capsys.readouterr().out.startswith("DEMO folder:")
