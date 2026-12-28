# Copyright 2026 James Liebel
# Licensed under the Apache License, Version 2.0. See LICENSE.
"""`ck doctor`: is everything set up? Each check says ok, warn or fail, and the line that fixes it.

Reads Kaggle at most once (to confirm the login and that you joined). Writes nothing unless --save, which creates
user.toml from the template when it doesn't exist yet (never overwrites).
"""

from __future__ import annotations

import importlib.metadata
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path

from . import __version__, userconf
from .errors import AuthError, CkError
from .timeutil import in_zone, next_reset


def _item(name: str, status: str, detail: str, fix: str = "") -> dict:
    return {"check": name, "status": status, "detail": detail, "fix": fix}


def _version(pkg: str) -> str | None:
    try:
        return importlib.metadata.version(pkg)
    except importlib.metadata.PackageNotFoundError:
        return None


def check_install() -> list[dict]:
    out = []
    py = ".".join(map(str, sys.version_info[:3]))
    out.append(_item("compkeeper", "ok", f"compkeeper {__version__} on Python {py}"))
    kaggle = _version("kaggle")
    if kaggle:
        out.append(_item("kaggle package", "ok", f"kaggle {kaggle}"))
    else:
        out.append(_item("kaggle package", "fail", "The kaggle package isn't installed.", "pip install kaggle"))
    mcp = _version("mcp")
    out.append(
        _item("mcp package", "ok", f"mcp {mcp}")
        if mcp
        else _item("mcp package", "warn", "No mcp package, so ck mcp won't start.", 'pip install "compkeeper[mcp]"')
    )
    found = shutil.which("ck")
    if found:
        out.append(_path_ck(found))
    else:
        out.append(
            _item(
                "ck on PATH",
                "warn",
                "The ck command isn't on PATH (or Windows Application Control blocks it).",
                "Use python -m compkeeper instead of ck, or add Python's Scripts folder to PATH.",
            )
        )
    return out


def _path_ck(found: str) -> dict:
    """The ck on PATH may be another install, or blocked by Windows Application Control: run it and compare."""
    import subprocess

    try:
        r = subprocess.run([found, "--version"], capture_output=True, text=True, timeout=20)
        said = (r.stdout + r.stderr).strip()
    except (OSError, subprocess.SubprocessError) as e:
        return _item("ck on PATH", "warn", f"{found} doesn't run ({e}).", "Use python -m compkeeper instead of ck.")
    if r.returncode != 0 or __version__ not in said:
        return _item(
            "ck on PATH",
            "warn",
            f"{found} is a different install or doesn't run (it said: {said[:80] or 'nothing'}).",
            "Use python -m compkeeper, or reinstall so ck on PATH is this one.",
        )
    return _item("ck on PATH", "ok", found)


def check_user_config() -> tuple[list[dict], userconf.UserConfig | None]:
    path = userconf.user_config_path()
    try:
        user = userconf.load_user(path)
    except CkError as e:
        return [_item("user.toml", "fail", e.message, e.fix)], None
    if not user.exists:
        return [_item("user.toml", "warn", f"Not created yet ({path}). Defaults apply.", "ck doctor --save")], user
    return [_item("user.toml", "ok", str(path))], user


def check_clock(tz: str) -> list[dict]:
    now = datetime.now(UTC)
    reset = in_zone(next_reset(now), tz)
    if tz.upper() != "UTC" and tz.lower() != "local":
        try:
            from zoneinfo import ZoneInfo

            ZoneInfo(tz)
        except Exception:
            return [
                _item("time zone", "fail", f"display_tz = {tz!r} isn't a zone name.", 'Use e.g. "America/Chicago".')
            ]
    local = now.astimezone()
    reset_local = next_reset(now).astimezone()
    detail = (
        f"Your computer says {local.strftime('%H:%M')} {local.tzname()}. Kaggle's day (the submission reset) starts "
        f"at 00:00 UTC, which is {reset_local.strftime('%H:%M')} {reset_local.tzname()}"
    )
    if tz.upper() != "UTC" and tz.lower() != "local":
        detail += f" ({reset.strftime('%H:%M')} in {tz})"
    detail += "."
    return [_item("clock", "ok", detail)]


def check_project(ctx) -> list[dict]:
    """Login, joined, config, service, state folder. ctx is None when there's no ck.toml."""
    out = []
    if ctx is None:
        out.append(_item("ck.toml", "warn", "No ck.toml in this folder or above.", "ck init <competition>"))
        return out
    out.append(_item("ck.toml", "ok", f"{ctx.cfg.root / 'ck.toml'} ({ctx.cfg.competition})"))
    if ctx.cfg.demo:
        out.append(_item("demo", "ok", "This is a demo folder: invented data, no Kaggle login is used or checked."))
        return out
    try:
        info = ctx.adapter.comp_info(ctx.cfg.competition)
        out.append(_item("login", "ok", "Kaggle accepted the login."))
        if info.joined:
            out.append(_item("joined", "ok", f"You joined {info.slug} and accepted its rules."))
        else:
            out.append(
                _item(
                    "joined",
                    "fail",
                    f"You haven't joined {info.slug} or accepted its rules.",
                    f"Open https://www.kaggle.com/competitions/{info.slug}/rules and click Join (or I Understand).",
                )
            )
    except AuthError as e:
        out.append(_item("login", "fail", e.message, e.fix))
    except CkError as e:
        out.append(_item("login", "warn", f"Couldn't reach Kaggle: {e.message}", e.fix))
    unknown = [k for k in userconf.ASK_ONCE if ctx.cfg.get(k) is None]
    if unknown:
        out.append(
            _item(
                "account settings",
                "warn",
                f"ck can't read these from Kaggle: {', '.join(unknown)}; it assumes the defaults.",
                "Set them once in user.toml (ck config shows where it is).",
            )
        )
    state = ctx.cfg.state_dir
    try:
        state.mkdir(parents=True, exist_ok=True)
        probe = state / ".doctor"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        out.append(_item("state folder", "ok", str(state)))
    except OSError as e:
        out.append(
            _item("state folder", "fail", f"Can't write {state}: {e}", "Set state_dir in ck.toml to a folder you own.")
        )
    from . import service

    try:
        s = service.status(ctx)
        if s["installed"]:
            out.append(_item("service", "ok", f"{s['name']} installed; last check {s['last_check_utc'] or 'not yet'}"))
        else:
            out.append(_item("service", "warn", "No timer runs ck watch for this folder.", "ck service install"))
    except CkError as e:
        out.append(_item("service", "warn", e.message, e.fix))
    return out


def run(ctx, save: bool = False) -> dict:
    items = check_install()
    user_items, _ = check_user_config()
    items += user_items
    saved = None
    if save:
        path = userconf.user_config_path()
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(userconf.USER_TEMPLATE, encoding="utf-8", newline="\n")
            saved = str(path)
            items = [i if i["check"] != "user.toml" else _item("user.toml", "ok", f"Created {path}") for i in items]
    items += check_clock(ctx.cfg.display_tz if ctx else "UTC")
    items += check_project(ctx)
    worst = (
        "fail"
        if any(i["status"] == "fail" for i in items)
        else "warn"
        if any(i["status"] == "warn" for i in items)
        else "ok"
    )
    return {"status": worst, "checks": items, "saved": saved, "where": str(Path.cwd()) if ctx is None else None}
