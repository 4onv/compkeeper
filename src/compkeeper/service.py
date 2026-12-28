# Copyright 2026 James Liebel
# Licensed under the Apache License, Version 2.0. See LICENSE.
"""`ck service`: run `ck watch --once` on a timer, with the scheduler your system already has.

Windows: a Task Scheduler task for your user, run with pythonw so no window opens.
macOS: a launchd agent in ~/Library/LaunchAgents. Linux: a systemd user timer in ~/.config/systemd/user (or, without
systemd, the crontab line to add yourself).

Always user scope: no admin rights, nothing system-wide. Without --yes it only shows the plan. It never touches a
file or task it didn't make (each one carries the compkeeper marker), and uninstall removes only its own.
"""

from __future__ import annotations

import hashlib
import os
import re
import shlex
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from xml.sax.saxutils import escape

from .config import check_slug
from .core import Context
from .errors import UsageError

MARKER = "compkeeper"
LABEL_PREFIX = "io.github.james-liebel.compkeeper."
Runner = Callable[[list[str]], "subprocess.CompletedProcess"]


def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=60)


def name_for(ctx: Context) -> str:
    """compkeeper-<competition>-<8 hex of the folder>: one task per project folder."""
    digest = hashlib.sha256(str(ctx.cfg.root.resolve()).lower().encode()).hexdigest()[:8]
    slug = re.sub(r"[^a-z0-9-]", "-", ctx.cfg.competition.lower())[:40]
    return f"compkeeper-{slug}-{digest}"


def _python(platform: str) -> str:
    """The Python running ck now. On Windows its pythonw.exe twin, so the timer never opens a window."""
    exe = Path(sys.executable)
    if platform == "win32":
        w = exe.with_name("pythonw.exe")
        if w.is_file():
            return str(w)
    return str(exe)


def _systemd_arg(arg: str) -> str:
    """One ExecStart word: double-quoted, with systemd's specifiers (%) and variables ($) taken literally."""
    arg = arg.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$")
    return f'"{arg}"'


def _cron_line(cmd: list[str]) -> str:
    """cron reads % as a newline, so escape it after shell quoting."""
    return " ".join(shlex.quote(a) for a in cmd).replace("%", "\\%")


def _comment_safe(text: str) -> str:
    return text.replace("--", "- -")


def _check_path(root: Path) -> None:
    if any(c in str(root) for c in "\n\r\0"):
        raise UsageError(
            "The project folder's name has a line break in it, so ck won't put it in a scheduler file.",
            "Move the project to a folder with a plain name, then run ck service install again.",
            id="service.unsupported",
        )


def _check_python() -> None:
    """uvx runs ck from a throwaway environment in uv's cache; a timer pointing there breaks when it's cleaned."""
    exe = str(Path(sys.executable)).replace("\\", "/").lower()
    if any(part in exe for part in ("/uv/cache/", "/uv/archive-v", "/.cache/uv/", "/uv/builds-v")):
        raise UsageError(
            "ck is running from uvx's temporary environment, so a timer pointing at it would break later.",
            "Install it for good (pip install compkeeper, or uv tool install compkeeper), then run ck service "
            "install from that.",
            id="service.unsupported",
        )


def command(ctx: Context, platform: str) -> list[str]:
    root = str(ctx.cfg.root.resolve())
    log = str(ctx.cfg.state_dir.resolve() / "service.log")
    return [_python(platform), "-m", "compkeeper", "--dir", root, "--log", log, "watch", "--once"]


def _interval(ctx: Context, interval: int | None) -> int:
    return max(60, int(interval or ctx.cfg.get("watch.interval")))


# ---------------------------------------------------------------------------
# what each system gets
# ---------------------------------------------------------------------------
def _windows(ctx: Context, name: str, cmd: list[str], every: int, home: Path) -> dict:
    xml_path = ctx.cfg.state_dir.resolve() / "service" / f"{name}.xml"
    args = subprocess.list2cmdline(cmd[1:])
    minutes = max(1, every // 60)
    desc = (
        f"{MARKER}: ck watch --once every {minutes} min for {escape(str(ctx.cfg.root))}. Remove: ck service uninstall"
    )
    xml = f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>{desc}</Description>
  </RegistrationInfo>
  <Triggers>
    <TimeTrigger>
      <StartBoundary>2026-01-01T00:00:00</StartBoundary>
      <Enabled>true</Enabled>
      <Repetition>
        <Interval>PT{minutes}M</Interval>
        <StopAtDurationEnd>false</StopAtDurationEnd>
      </Repetition>
    </TimeTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <ExecutionTimeLimit>PT10M</ExecutionTimeLimit>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(cmd[0])}</Command>
      <Arguments>{escape(args)}</Arguments>
      <WorkingDirectory>{escape(str(ctx.cfg.root.resolve()))}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""
    return {
        "files": [{"path": str(xml_path), "content": xml, "encoding": "utf-16"}],
        "install": [["schtasks", "/Create", "/TN", name, "/XML", str(xml_path), "/F"]],
        "uninstall": [["schtasks", "/Delete", "/TN", name, "/F"]],
        "status": ["schtasks", "/Query", "/TN", name, "/FO", "LIST", "/V"],
        "where": f"Task Scheduler > Task Scheduler Library > {name}",
    }


def _mac(ctx: Context, name: str, cmd: list[str], every: int, home: Path) -> dict:
    label = LABEL_PREFIX + name.removeprefix("compkeeper-")
    plist = home / "Library" / "LaunchAgents" / f"{label}.plist"
    log = escape(cmd[cmd.index("--log") + 1])
    args = "\n".join(f"    <string>{escape(a)}</string>" for a in cmd)
    note = _comment_safe(
        f"{MARKER}: ck watch once per interval for {escape(str(ctx.cfg.root))}. Remove: ck service uninstall"
    )
    content = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<!-- {note} -->
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>{label}</string>
  <key>ProgramArguments</key>
  <array>
{args}
  </array>
  <key>StartInterval</key>
  <integer>{every}</integer>
  <key>RunAtLoad</key>
  <true/>
  <key>StandardOutPath</key>
  <string>{log}</string>
  <key>StandardErrorPath</key>
  <string>{log}</string>
</dict>
</plist>
"""
    uid = os.getuid() if hasattr(os, "getuid") else 501
    return {
        "files": [{"path": str(plist), "content": content, "encoding": "utf-8"}],
        "install": [["launchctl", "bootstrap", f"gui/{uid}", str(plist)]],
        "uninstall": [["launchctl", "bootout", f"gui/{uid}/{label}"]],
        "status": ["launchctl", "print", f"gui/{uid}/{label}"],
        "where": str(plist),
    }


def _linux(ctx: Context, name: str, cmd: list[str], every: int, home: Path, has_systemd: bool) -> dict:
    if not has_systemd:
        minutes = max(1, every // 60)
        return {
            "files": [],
            "install": [],
            "uninstall": [],
            "status": None,
            "cron": f"*/{minutes} * * * * {_cron_line(cmd)}  # {MARKER}",
            "where": "your crontab (crontab -e)",
        }
    unit_dir = home / ".config" / "systemd" / "user"
    service = f"""# {MARKER}: ck watch --once for {ctx.cfg.root}. Remove with: ck service uninstall
[Unit]
Description=compkeeper watch for {ctx.cfg.competition}

[Service]
Type=oneshot
ExecStart={" ".join(_systemd_arg(a) for a in cmd)}
"""
    timer = f"""# {MARKER}: runs {name}.service every {every} s. Remove with: ck service uninstall
[Unit]
Description=compkeeper watch timer for {ctx.cfg.competition}

[Timer]
OnBootSec=2min
OnUnitActiveSec={every}s
Persistent=true

[Install]
WantedBy=timers.target
"""
    return {
        "files": [
            {"path": str(unit_dir / f"{name}.service"), "content": service, "encoding": "utf-8"},
            {"path": str(unit_dir / f"{name}.timer"), "content": timer, "encoding": "utf-8"},
        ],
        "install": [
            ["systemctl", "--user", "daemon-reload"],
            ["systemctl", "--user", "enable", "--now", f"{name}.timer"],
        ],
        "uninstall": [["systemctl", "--user", "disable", "--now", f"{name}.timer"]],
        "after_uninstall": [["systemctl", "--user", "daemon-reload"]],
        "status": ["systemctl", "--user", "list-timers", f"{name}.timer", "--all", "--no-pager"],
        "where": str(unit_dir),
    }


def plan(
    ctx: Context,
    interval: int | None = None,
    platform: str | None = None,
    home: Path | None = None,
    has_systemd: bool | None = None,
) -> dict:
    platform = platform or sys.platform
    home = home or Path.home()
    _check_path(ctx.cfg.root.resolve())
    _check_python()
    check_slug(ctx.cfg.competition, "ck.toml")  # it goes into file names and unit descriptions
    name = name_for(ctx)
    cmd = command(ctx, platform)
    every = _interval(ctx, interval)
    if platform == "win32":
        p = _windows(ctx, name, cmd, every, home)
    elif platform == "darwin":
        p = _mac(ctx, name, cmd, every, home)
    elif platform.startswith("linux"):
        if has_systemd is None:
            has_systemd = bool(_which("systemctl")) and Path("/run/systemd/system").exists()
        p = _linux(ctx, name, cmd, every, home, has_systemd)
    else:
        raise UsageError(
            f"ck service doesn't know how to schedule on {platform}.",
            "Run ck watch --once from your own scheduler every 10 minutes.",
            id="service.unsupported",
        )
    for f in p["files"]:
        f["sha256"] = hashlib.sha256(f["content"].encode("utf-8")).hexdigest()
    return {"platform": platform, "name": name, "interval_s": every, "command": cmd, **p}


def _which(exe: str) -> str | None:
    import shutil

    return shutil.which(exe)


def _check_ours(path: Path) -> None:
    if path.is_file():
        try:
            text = path.read_bytes().decode("utf-16" if path.suffix == ".xml" else "utf-8", errors="ignore")
        except OSError:
            text = ""
        if MARKER not in text:
            raise UsageError(
                f"{path} already exists and ck didn't write it, so ck won't replace it.",
                "Move or remove that file yourself, then run ck service install again.",
                id="usage.exists",
            )


def _do(cmds: list[list[str]], runner: Runner) -> list[dict]:
    out = []
    for c in cmds:
        try:
            r = runner(c)
        except (OSError, subprocess.SubprocessError) as e:
            raise UsageError(
                f"Could not run {c[0]}: {e}",
                "Check that it's installed, or schedule ck watch --once yourself.",
                id="service.failed",
            ) from e
        out.append({"cmd": c, "rc": r.returncode, "output": ((r.stdout or "") + (r.stderr or "")).strip()[-400:]})
        if r.returncode != 0:
            raise UsageError(
                f"{' '.join(c[:3])} failed: {out[-1]['output'] or 'exit ' + str(r.returncode)}",
                "Nothing system-wide was changed. Run ck service status to see what's there.",
                id="service.failed",
                ran=out,
            )
    return out


def install(ctx: Context, yes: bool = False, interval: int | None = None, runner: Runner | None = None, **kw) -> dict:
    runner = runner or _run
    p = plan(ctx, interval, **kw)
    if not yes or p.get("cron"):
        return {**p, "action": "install", "done": False}
    for f in p["files"]:
        _check_ours(Path(f["path"]))
    for f in p["files"]:
        path = Path(f["path"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f["content"], encoding=f["encoding"], newline="\n" if f["encoding"] == "utf-8" else None)
    ctx.cfg.state_dir.mkdir(parents=True, exist_ok=True)
    ran = _do(p["install"], runner)
    return {**p, "action": "install", "done": True, "ran": ran}


def uninstall(ctx: Context, yes: bool = False, runner: Runner | None = None, **kw) -> dict:
    runner = runner or _run
    p = plan(ctx, **kw)
    if not yes or p.get("cron"):
        return {**p, "action": "uninstall", "done": False}
    ran = []
    for c in p["uninstall"]:  # a task that's already gone is fine
        try:
            r = runner(c)
            ran.append({"cmd": c, "rc": r.returncode, "output": ((r.stdout or "") + (r.stderr or "")).strip()[-400:]})
        except (OSError, subprocess.SubprocessError) as e:
            ran.append({"cmd": c, "rc": None, "output": str(e)})
    removed = []
    for f in p["files"]:
        path = Path(f["path"])
        if path.is_file():
            _check_ours(path)
            path.unlink()
            removed.append(str(path))
    for c in p.get("after_uninstall", []):
        try:
            runner(c)
        except (OSError, subprocess.SubprocessError):
            pass
    return {**p, "action": "uninstall", "done": True, "ran": ran, "removed": removed}


def status(ctx: Context, runner: Runner | None = None, **kw) -> dict:
    runner = runner or _run
    p = plan(ctx, **kw)
    installed, detail = False, ""
    if p["status"]:
        try:
            r = runner(p["status"])
            detail = ((r.stdout or "") + (r.stderr or "")).strip()[-800:]
            installed = r.returncode == 0 and (p["platform"] != "linux" or p["name"] in detail)
        except (OSError, subprocess.SubprocessError) as e:
            detail = str(e)
    log = ctx.cfg.state_dir / "service.log"
    tail = log.read_text(encoding="utf-8", errors="replace").splitlines()[-5:] if log.is_file() else []
    return {
        **p,
        "action": "status",
        "installed": installed,
        "detail": detail,
        "last_check_utc": ctx.store.get_state("monitor_last_check_utc"),
        "log": str(log),
        "log_tail": tail,
    }
