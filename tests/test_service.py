"""`ck service`: the files and commands for each system, with a fake runner and a fake home. Nothing is installed."""

import json
import subprocess
import xml.dom.minidom
from pathlib import Path

import pytest

from compkeeper import service
from compkeeper.cli import main
from compkeeper.errors import UsageError


class Runner:
    def __init__(self, rc=0, out=""):
        self.cmds, self.rc, self.out = [], rc, out

    def __call__(self, cmd):
        self.cmds.append(cmd)
        return subprocess.CompletedProcess(cmd, self.rc, self.out, "")


def test_plan_without_yes_changes_nothing(env, tmp_path):
    r = Runner()
    d = service.install(env.ctx, runner=r, platform="linux", home=tmp_path / "home", has_systemd=True)
    assert not d["done"] and r.cmds == [] and not (tmp_path / "home").exists()


def test_windows_task_is_user_scope_windowless_and_marked(env, tmp_path):
    r = Runner()
    d = service.install(env.ctx, True, 900, runner=r, platform="win32", home=tmp_path)
    xml_path = Path(d["files"][0]["path"])
    raw = xml_path.read_bytes()
    assert raw[:2] in (b"\xff\xfe", b"\xfe\xff")  # UTF-16 with a BOM, as schtasks wants
    doc = xml.dom.minidom.parseString(raw)
    text = lambda tag: doc.getElementsByTagName(tag)[0].firstChild.data  # noqa: E731
    assert text("RunLevel") == "LeastPrivilege" and text("LogonType") == "InteractiveToken"
    assert text("Interval") == "PT15M" and text("MultipleInstancesPolicy") == "IgnoreNew"
    assert "compkeeper" in text("Description") and "watch --once" in text("Arguments")
    assert "--log" in text("Arguments")
    assert r.cmds == [["schtasks", "/Create", "/TN", d["name"], "/XML", str(xml_path), "/F"]]
    assert d["name"].startswith("compkeeper-example-comp-")
    r2 = Runner()
    out = service.uninstall(env.ctx, True, runner=r2, platform="win32", home=tmp_path)
    assert r2.cmds == [["schtasks", "/Delete", "/TN", d["name"], "/F"]] and not xml_path.exists()
    assert out["removed"] == [str(xml_path)]


def test_mac_launch_agent_in_the_users_library(env, tmp_path):
    r = Runner()
    d = service.install(env.ctx, True, runner=r, platform="darwin", home=tmp_path)
    plist = Path(d["files"][0]["path"])
    assert plist.parent == tmp_path / "Library" / "LaunchAgents" and plist.name.startswith(service.LABEL_PREFIX)
    body = plist.read_text(encoding="utf-8")
    assert "<integer>600</integer>" in body and "<string>--once</string>" in body
    assert r.cmds[0][:2] == ["launchctl", "bootstrap"] and r.cmds[0][2].startswith("gui/")


def test_linux_systemd_user_timer_or_a_crontab_line(env, tmp_path):
    r = Runner()
    d = service.install(env.ctx, True, runner=r, platform="linux", home=tmp_path, has_systemd=True)
    unit_dir = tmp_path / ".config" / "systemd" / "user"
    assert sorted(p.name for p in unit_dir.iterdir()) == sorted([f"{d['name']}.service", f"{d['name']}.timer"])
    assert "OnUnitActiveSec=600s" in (unit_dir / f"{d['name']}.timer").read_text(encoding="utf-8")
    assert r.cmds == [
        ["systemctl", "--user", "daemon-reload"],
        ["systemctl", "--user", "enable", "--now", f"{d['name']}.timer"],
    ]
    assert all("sudo" not in c and "--system" not in c for c in r.cmds)
    cron = service.install(env.ctx, True, runner=Runner(), platform="linux", home=tmp_path / "x", has_systemd=False)
    assert not cron["done"] and cron["cron"].startswith("*/10 * * * * ") and "watch --once" in cron["cron"]


def test_never_replaces_a_file_it_did_not_write(env, tmp_path):
    p = service.plan(env.ctx, platform="darwin", home=tmp_path)
    target = Path(p["files"][0]["path"])
    target.parent.mkdir(parents=True)
    target.write_text("someone else's agent", encoding="utf-8")
    r = Runner()
    with pytest.raises(UsageError) as e:
        service.install(env.ctx, True, runner=r, platform="darwin", home=tmp_path)
    assert (
        e.value.id == "usage.exists" and r.cmds == [] and target.read_text(encoding="utf-8") == "someone else's agent"
    )


def test_a_failed_scheduler_command_is_a_service_error(env, tmp_path):
    with pytest.raises(UsageError) as e:
        service.install(env.ctx, True, runner=Runner(rc=1, out="Access is denied."), platform="win32", home=tmp_path)
    assert e.value.id == "service.failed" and "Access is denied" in e.value.message


def test_unknown_system_is_unsupported(env):
    with pytest.raises(UsageError) as e:
        service.plan(env.ctx, platform="sunos5")
    assert e.value.id == "service.unsupported"


def test_cli_service_install_shows_the_plan_only(env, capsys):
    assert main(["--dir", str(env.root), "service", "install"], adapter=env.fake) == 0
    out = capsys.readouterr().out
    assert "Nothing changed yet" in out and "ck service install --yes" in out
    assert main(["--dir", str(env.root), "--json", "service", "install"], adapter=env.fake) == 0
    assert json.loads(capsys.readouterr().out)["done"] is False


def test_log_flag_sends_output_to_a_file(env, capsys):
    log = env.root / ".ck" / "service.log"
    assert main(["--dir", str(env.root), "--log", str(log), "watch", "--once"], adapter=env.fake) == 0
    assert capsys.readouterr().out == "" and log.read_text(encoding="utf-8").startswith("-- ")


def test_a_hostile_competition_name_never_reaches_a_unit_file(env, tmp_path):
    """Review B1: a newline in the slug used to add an ExecStartPre line to the systemd units."""
    from compkeeper.config import load

    toml = env.root / "ck.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8").replace(
            'competition = "example-comp"', 'competition = "titanic\\nExecStartPre=/bin/sh -c id"'
        ),
        encoding="utf-8",
    )
    with pytest.raises(UsageError) as e:
        load(env.root)
    assert e.value.id == "config.bad"
    env.cfg.competition = "titanic\nExecStartPre=/bin/sh -c id"  # even if a Config is built by hand
    with pytest.raises(UsageError):
        service.plan(env.ctx, platform="linux", home=tmp_path, has_systemd=True)


def test_folder_paths_are_escaped_for_each_scheduler(make_env, tmp_path):
    root = tmp_path / "100%h $HOME -- x"
    root.mkdir()
    env = make_env()
    env.cfg.root = root
    linux = service.plan(env.ctx, platform="linux", home=tmp_path, has_systemd=True)
    unit = linux["files"][0]["content"]
    exec_line = next(ln for ln in unit.splitlines() if ln.startswith("ExecStart="))
    assert "100%%h $$HOME" in exec_line and "100%h" not in exec_line and exec_line.count('"') % 2 == 0
    assert all("ExecStartPre" not in f["content"] for f in linux["files"])
    cron = service.plan(env.ctx, platform="linux", home=tmp_path, has_systemd=False)["cron"]
    assert "100\\%h" in cron
    mac = service.plan(env.ctx, platform="darwin", home=tmp_path)["files"][0]["content"]
    xml.dom.minidom.parseString(mac.encode("utf-8"))  # "--" in the folder name can't break the comment
    win = service.plan(env.ctx, platform="win32", home=tmp_path)["files"][0]["content"]
    xml.dom.minidom.parseString(win.encode("utf-16"))


def test_a_line_break_in_the_folder_is_refused(env, tmp_path):
    env.cfg.root = Path("/tmp/a\nExecStartPre=/bin/sh")
    with pytest.raises(UsageError) as e:
        service.plan(env.ctx, platform="linux", home=tmp_path, has_systemd=True)
    assert e.value.id == "service.unsupported"


def test_the_plan_shows_each_file_it_would_write_with_a_hash(env, capsys):
    assert main(["--dir", str(env.root), "service", "install"], adapter=env.fake) == 0
    out = capsys.readouterr().out
    assert "(sha256 " in out and "    | " in out and "watch" in out


def test_a_uvx_throwaway_python_is_refused(env, tmp_path, monkeypatch):
    """Review S7: a timer pointing at uv's cache breaks when the cache is cleaned."""
    monkeypatch.setattr(service.sys, "executable", "C:/Users/a/AppData/Local/uv/cache/archive-v0/x/Scripts/python.exe")
    with pytest.raises(UsageError) as e:
        service.plan(env.ctx, platform="win32", home=tmp_path)
    assert "uv tool install" in e.value.fix


def test_windows_notifications_open_no_console(monkeypatch):
    """Review S3: under the windowless timer, PowerShell opened a console window for each notification."""
    from compkeeper import notify

    seen = {}

    class FakePopen:
        def __init__(self, cmd, **kw):
            seen.update(cmd=cmd, **kw)
            self.stdin = type("S", (), {"write": lambda s, t: None, "close": lambda s: None})()

    monkeypatch.setattr(notify.sys, "platform", "win32")
    monkeypatch.setattr(notify.shutil, "which", lambda exe: "powershell.exe")
    monkeypatch.setattr(notify.subprocess, "Popen", FakePopen)
    monkeypatch.setattr(notify.subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    assert notify.desktop("hi")
    assert seen["creationflags"] == 0x08000000 and "Hidden" in seen["cmd"]
