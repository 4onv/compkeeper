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
