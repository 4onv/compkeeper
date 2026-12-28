# Copyright 2026 James Liebel
# Licensed under the Apache License, Version 2.0. See LICENSE.
"""user.toml and the effective settings.

ck.toml belongs to one competition folder. user.toml belongs to you: your Kaggle account's limits (quota reserve,
session caps, things the API can't tell ck) and how you like to be told about things (notifications, quiet hours,
display zone). It lives in your config folder, so every competition folder shares it.

Precedence, highest first: a command-line flag, ck.toml, user.toml, the built-in default. Two kinds of setting take
the strictest value instead: the quota reserves (ck.toml can raise yours, never lower it) and your own daily
submission cap (the lower one wins, and the team's live limit still applies on top).
"""

from __future__ import annotations

import os
import re
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .errors import UsageError

DEFAULT_NOTIFY = [
    "submission",
    "kernel.complete",
    "kernel.error",
    "kernel.cancelled",
    "kernel.queued_long",
    "kernel.secret",
    "quota.low",
    "deadline",
]
ALERT_TYPES = {
    "submission.scored": "a submission got a score",
    "submission.failed": "a submission failed (with Kaggle's reason)",
    "submission.replaced": "a submission was replaced by the private rerun",
    "submission.done": "a submission finished without a score (no leaderboard)",
    "kernel.queued": "a notebook run is queued",
    "kernel.running": "a notebook run started",
    "kernel.queued_long": "a notebook run has been queued longer than queued_alert_h",
    "kernel.complete": "a notebook run finished (log and outputs fetched)",
    "kernel.error": "a notebook run failed (last log lines included)",
    "kernel.cancelled": "a notebook run was cancelled",
    "kernel.secret": "a token or key showed up in a notebook log (shown masked)",
    "quota.low": "usable GPU or TPU hours dropped below alert_margin_h",
    "quota.reset": "the weekly quota reset",
    "deadline": "a deadline is 48, 24 or 3 hours away (with a final picks reminder)",
}
NOTIFY_CHOICES = set(ALERT_TYPES) | {"all", "submission", "kernel", "quota"}


@dataclass(frozen=True)
class Spec:
    kind: str  # bool | str | int | hours | duration | list | quiet
    default: object
    help: str
    tables: tuple[str, ...] = ("user", "ck")  # where it may be set
    strict: str = ""  # "max" or "min": the strictest of user.toml and ck.toml wins


# Every setting besides the per-competition ones at the top of ck.toml (competition, reserve, allow_submit, ...).
SPECS: dict[str, Spec] = {
    "display_tz": Spec("str", "UTC", 'Zone for showing times, e.g. "America/Chicago", or "local". Stored in UTC.'),
    "watch.desktop": Spec("bool", False, "A desktop notification for each alert from ck watch."),
    "watch.webhook": Spec("str", "", "Discord or Slack webhook for alerts. Works like a password."),
    "watch.notify": Spec("list", DEFAULT_NOTIFY, "Which alerts notify you. The rest are only logged."),
    "watch.quiet_hours": Spec(
        "quiet", "", 'Hold notifications in these hours, e.g. "23:00-07:00" (your computer\'s time).'
    ),
    "watch.interval": Spec("duration", 600, "Seconds between checks for ck service and ck watch --forever (min 60)."),
    "quota.reserve_gpu_h": Spec("hours", 0.0, "GPU hours to keep for yourself.", strict="max"),
    "quota.reserve_tpu_h": Spec("hours", 0.0, "TPU hours to keep for yourself.", strict="max"),
    "quota.alert_margin_h": Spec("hours", 2.0, "Alert when usable hours (after the reserve) drop below this."),
    "kernels.discover": Spec(
        "bool",
        False,
        "Also watch your notebooks that ran in the last 24 hours. Turn it on in one folder only: it covers the whole "
        "account, so two folders would both fetch and notify about the same runs.",
        tables=("ck",),
    ),
    "kernels.fetch": Spec("list", ["*.csv", "*.log", "*.txt", "*.json"], "Output files fetched when a run ends."),
    "kernels.fetch_max_mb": Spec("int", 200, "Most MB of outputs fetched per notebook version."),
    "kernels.keep_versions": Spec("int", 5, "Fetched versions kept per notebook in .ck/kernels (older are pruned)."),
    "kernels.queued_alert_h": Spec("hours", 6.0, "Alert when a run has been queued this long."),
    "account.phone_verified": Spec(
        "bool", None, "Kaggle needs a verified phone for GPU and internet. ck can't read it.", ("user",)
    ),
    "account.gpu_sessions": Spec("int", 2, "Batch GPU sessions at once (Kaggle doesn't publish it).", ("user",)),
    "account.tpu_sessions": Spec("int", 1, "Batch TPU sessions at once.", ("user",)),
    "account.session_hours_cpu": Spec("hours", 12.0, "Longest CPU session.", ("user",)),
    "account.session_hours_gpu": Spec("hours", 12.0, "Longest GPU session.", ("user",)),
    "account.session_hours_tpu": Spec("hours", 9.0, "Longest TPU session.", ("user",)),
    "account.daily_submissions": Spec(
        "int", None, "Your own cap on submissions per competition per day, below the team's.", strict="min"
    ),
}
TABLES = ("watch", "quota", "kernels", "account")
# What ck can't read from Kaggle and asks about once (in ck doctor), with the line to add to user.toml.
ASK_ONCE = {"account.phone_verified": "phone_verified = true"}


def config_dir() -> Path:
    """The folder user.toml lives in: %APPDATA%/compkeeper, ~/Library/Application Support/compkeeper, or
    $XDG_CONFIG_HOME/compkeeper (~/.config/compkeeper)."""
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = str(Path.home() / "Library" / "Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "compkeeper"


def user_config_path() -> Path:
    override = os.environ.get("CK_USER_CONFIG")
    return Path(override).expanduser() if override else config_dir() / "user.toml"


def parse_duration(value) -> int:
    """600, "600", "90s", "10m", "1h" -> seconds."""
    if isinstance(value, bool):
        raise ValueError("not a duration")
    if isinstance(value, int | float):
        return int(value)
    m = re.fullmatch(r"\s*(\d+)\s*([smh]?)\s*", str(value))
    if not m:
        raise ValueError("not a duration")
    return int(m.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600}[m.group(2)]


def parse_quiet(value: str) -> tuple[int, int] | None:
    """ "23:00-07:00" -> (1380, 420), minutes after midnight. Empty -> None."""
    if not value:
        return None
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*", value)
    if not m or int(m.group(2)) > 59 or int(m.group(4)) > 59:
        raise ValueError("not a time range")
    a, b = int(m.group(1)) * 60 + int(m.group(2)), int(m.group(3)) * 60 + int(m.group(4))
    if a >= 24 * 60 or b >= 24 * 60:
        raise ValueError("not a time range")
    return a, b


def in_quiet_hours(quiet: str, minute_of_day: int) -> bool:
    rng = parse_quiet(quiet)
    if not rng:
        return False
    a, b = rng
    return a <= minute_of_day < b if a <= b else (minute_of_day >= a or minute_of_day < b)


def wants(notify: list[str], alert_type: str) -> bool:
    """Does the notify list include this alert? "kernel" covers every kernel.* alert, "all" covers everything."""
    return "all" in notify or alert_type in notify or alert_type.split(".")[0] in notify


def _bad(message: str, fix: str) -> UsageError:
    return UsageError(message, fix, id="config.bad")


def check_value(key: str, value, where: str):
    """Validate one setting; returns the cleaned value or raises UsageError with the line to write."""
    spec = SPECS[key]
    name = key.split(".")[-1]
    example = {
        "bool": f"{name} = true",
        "str": f'{name} = "..."',
        "int": f"{name} = 2",
        "hours": f"{name} = 3",
        "duration": f'{name} = "10m"',
        "list": f'{name} = ["a", "b"]',
        "quiet": f'{name} = "23:00-07:00"',
    }[spec.kind]
    if spec.kind == "bool" and not isinstance(value, bool):
        raise _bad(f"{key} in {where} must be true or false without quotes.", f"Write it like this: {example}")
    wrong = _bad(f"{key} in {where} has the wrong type ({value!r}).", f"Write it like this: {example}")
    if spec.kind == "int":
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise wrong
    elif spec.kind == "hours":
        if not isinstance(value, int | float) or isinstance(value, bool) or value < 0:
            raise wrong
        value = float(value)
    elif spec.kind == "duration":
        try:
            value = max(60, parse_duration(value))
        except ValueError as e:
            raise wrong from e
    elif spec.kind == "list":
        if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
            raise wrong
        unknown = [x for x in value if x not in NOTIFY_CHOICES] if key == "watch.notify" else []
        if unknown:
            raise _bad(
                f"{key} in {where} has an unknown alert: {unknown[0]}.",
                "Choose from: " + ", ".join(sorted(NOTIFY_CHOICES)),
            )
    elif spec.kind == "quiet":
        try:
            parse_quiet(value if isinstance(value, str) else "x")
        except ValueError as e:
            raise wrong from e
    elif spec.kind == "str":
        if not isinstance(value, str):
            raise wrong
        if key == "watch.webhook" and value and not value.startswith("https://"):
            raise _bad(
                f"[watch] webhook in {where} must be an https:// address.",
                'Copy the webhook URL from Discord or Slack: webhook = "https://..."',
            )
    return value


def _belongs_in_user(key: str, where: str) -> UsageError:
    return _bad(
        f"{key} belongs in user.toml (it's about your account), not in {where}.",
        f"Move it to {user_config_path()} (create that file with: ck doctor --save)",
    )


def read_tables(data: dict, where: str, kind: str) -> dict:
    """The settings in a parsed ck.toml or user.toml, as {key: value}. kind is "user" or "ck"."""
    out = {}
    if kind == "user" and "display_tz" in data:
        out["display_tz"] = check_value("display_tz", data["display_tz"], where)
    for table in TABLES:
        section = data.get(table)
        if section is None:
            continue
        if not isinstance(section, dict):
            raise _bad(f"[{table}] in {where} must be a table.", f"Write it as a [{table}] section.")
        for name, value in section.items():
            key = f"{table}.{name}"
            if key == "account.session_hours" and isinstance(value, dict):  # session_hours = { cpu = 12, ... }
                for acc, hours in value.items():
                    sub = f"account.session_hours_{acc}"
                    if sub not in SPECS:
                        raise _bad(f"{key} in {where} has an unknown accelerator {acc!r}.", "Use cpu, gpu or tpu.")
                    if kind not in SPECS[sub].tables:
                        raise _belongs_in_user(key, where)
                    out[sub] = check_value(sub, hours, where)
                continue
            if key not in SPECS:
                known = sorted(k.split(".")[1] for k in SPECS if k.startswith(table + "."))
                raise _bad(
                    f"[{table}] in {where} has an unknown setting: {name}.",
                    f"Settings there: {', '.join(known)}. See: ck config",
                )
            if kind not in SPECS[key].tables:
                raise _belongs_in_user(key, where)
            out[key] = check_value(key, value, where)
    return out


@dataclass
class UserConfig:
    path: Path
    exists: bool
    values: dict = field(default_factory=dict)


def load_user(path: Path | None = None) -> UserConfig:
    path = path or user_config_path()
    if not path.is_file():
        return UserConfig(path, False)
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise _bad(f"{path} is not valid TOML: {e}", "Fix the line it names.") from e
    return UserConfig(path, True, read_tables(data, str(path), "user"))


def resolve(ck_values: dict, user: UserConfig, flags: dict | None = None) -> dict:
    """Every setting as {key: (value, source)}; source is flag, ck.toml, user.toml or default."""
    flags = flags or {}
    out = {}
    for key, spec in SPECS.items():
        if flags.get(key) is not None:
            out[key] = (flags[key], "flag")
            continue
        candidates = [(ck_values[key], "ck.toml")] if key in ck_values else []
        if key in user.values:
            candidates.append((user.values[key], "user.toml"))
        if spec.strict and len(candidates) == 2:
            pick = max if spec.strict == "max" else min
            out[key] = pick(candidates, key=lambda c: c[0])
        elif candidates:
            out[key] = candidates[0]
        else:
            out[key] = (spec.default, "default")
    return out


USER_TEMPLATE = """# compkeeper user settings, shared by every competition folder on this computer.
# `ck config` shows every setting and where its value came from.

# display_tz = "America/Chicago"   # or "local". Times are stored in UTC either way.

[account]
# ck can't read these from Kaggle. A commented line means the default is used.
# phone_verified = true     # Kaggle needs a verified phone for GPU and internet in notebooks
# gpu_sessions = 2          # batch GPU sessions at once (Kaggle doesn't publish it)
# tpu_sessions = 1
# session_hours = { cpu = 12, gpu = 12, tpu = 9 }
# daily_submissions = 3     # your own cap per competition per day, if you want one below the team's

[quota]
reserve_gpu_h = 0           # GPU hours you keep for yourself; ck tells agents to leave them
reserve_tpu_h = 0
alert_margin_h = 2          # alert when usable hours drop below this

[watch]
desktop = false
# webhook = "https://discord.com/api/webhooks/..."   # works like a password: keep this file private
# quiet_hours = "23:00-07:00"   # in your computer's own time
# interval = "10m"
# notify = ["submission", "kernel.complete", "kernel.error", "kernel.queued_long", "quota.low", "deadline"]

[kernels]
# fetch = ["*.csv", "*.log", "*.txt", "*.json"]
# fetch_max_mb = 200
# queued_alert_h = 6
"""
