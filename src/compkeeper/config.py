# Copyright 2026 James Liebel
# Licensed under the Apache License, Version 2.0. See LICENSE.
"""ck.toml: the project settings. Found by walking up from the current folder."""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import userconf
from .errors import UsageError
from .profile import check_overrides

CONFIG_NAME = "ck.toml"
STATE_DIR = ".ck"


@dataclass
class Config:
    competition: str
    root: Path
    reserve: int = 0
    allow_submit: bool = True
    check_notebook: bool = True  # before a notebook submit, check the version finished and wrote the output file
    fill_queue: str = "fill_queue.txt"
    display_tz: str = "UTC"
    output_file: str = "submission.csv"  # code competitions: the file your notebook writes
    team: str = ""  # optional: your team name on the leaderboard (auto-detected if empty)
    profile: dict = field(default_factory=dict)  # [profile]: overrides for what ck detected (see `ck profile`)
    state_dir_setting: str = ""  # state_dir in ck.toml: keep .ck somewhere else (e.g. outside a synced folder)
    demo: bool = False  # demo = true: a practice project backed by invented data; nothing reaches Kaggle
    ck_values: dict = field(default_factory=dict)  # [watch], [quota], [kernels] as written in ck.toml
    settings: dict = field(default_factory=dict)  # every setting as {key: (value, source)}, see userconf.resolve
    user_path: Path | None = None  # where user.toml is (or would be)

    def get(self, key: str):
        """The effective value of a setting (flag > CK_* > ck.toml > user.toml > default)."""
        if key in self.settings:
            return self.settings[key][0]
        if key in self.ck_values:
            return self.ck_values[key]
        return userconf.SPECS[key].default

    @property
    def watch_desktop(self) -> bool:
        return bool(self.get("watch.desktop"))

    @property
    def watch_webhook(self) -> str:
        return str(self.get("watch.webhook") or "")

    @property
    def state_dir(self) -> Path:
        override = os.environ.get("CK_STATE_DIR") or self.state_dir_setting
        if override:
            path = Path(override).expanduser()
            return path if path.is_absolute() else self.root / path
        return self.root / STATE_DIR

    @property
    def db_path(self) -> Path:
        return self.state_dir / "state.db"

    @property
    def queue_path(self) -> Path:
        return self.root / self.fill_queue


TEMPLATE = """# compkeeper settings. Docs: https://github.com/James-Liebel/compkeeper
competition = "{competition}"

# Daily submission slots ck will never use. They stay free for you.
reserve = 0

# true: `ck submit --yes`, `ck fill --yes` and AI agents (through `ck mcp`) may submit.
# false: ck never submits; it only shows what it would do. Safety checks run either way.
allow_submit = true

# Text file used by `ck fill`, relative to this folder. One submission per line; see the README.
fill_queue = "fill_queue.txt"

# Code competitions: the file name your notebook writes (ck init fills this in from the sample submission).
output_file = "{output_file}"

# Code competitions: before a submit, check that the notebook version finished and wrote output_file.
# Set to false only if the check is wrong for this competition.
check_notebook = true

# Only changes how times are shown. Stored times are always UTC. Example: "America/Chicago", or "local"
display_tz = "UTC"

# `ck watch` checks your submissions, notebook runs and GPU quota, and can tell you elsewhere. Settings you want in
# every competition go in user.toml instead (see: ck config).
[watch]
desktop = false   # true: a desktop notification for each alert
# webhook = "https://discord.com/api/webhooks/..."   # Discord or Slack. The URL is a password: keep this file private.
# quiet_hours = "23:00-07:00"

# ck reads the competition's rules itself (see them with: ck profile). Uncomment a line only to correct it.
[profile]
# direction = "lower"          # higher or lower scores are better
# picks = 1                    # how many final submissions you may select
# sample = "sample_submission.csv"   # which sample file applies, when there are several
# file_types = [".csv", ".zip"]      # file endings Kaggle accepts here
# kind = "simulation"          # file, notebook, simulation or no_leaderboard
"""


def write_default(root: Path, competition: str, output_file: str = "submission.csv") -> Path:
    path = root / CONFIG_NAME
    path.write_text(TEMPLATE.format(competition=competition, output_file=output_file), encoding="utf-8")
    return path


SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,99}")


def check_slug(name: str, where: str = "ck.toml") -> str:
    """A Kaggle competition name as in its URL: lowercase letters, digits and hyphens. Anything else is refused,
    because the name ends up in file names, links and (with ck service) scheduler files."""
    slug = name.strip().lower()
    if not SLUG.fullmatch(slug):
        raise _bad(
            f"The competition name in {where} isn't a Kaggle name: {name[:60]!r}.",
            'Use the name from the competition URL, only letters, digits and hyphens, e.g. competition = "titanic"',
        )
    return slug


def find_root(start: Path) -> Path | None:
    for folder in [start, *start.parents]:
        if (folder / CONFIG_NAME).is_file():
            return folder
    return None


def _bad(message: str, fix: str) -> UsageError:
    return UsageError(message, fix, id="config.bad")


def load(start: Path, flags: dict | None = None, user: userconf.UserConfig | None = None) -> Config:
    root = find_root(start.resolve())
    if root is None:
        raise UsageError(
            "No ck.toml found in this folder or above it.", "Run: ck init <competition-name>", id="usage.no_config"
        )
    try:
        data = tomllib.loads((root / CONFIG_NAME).read_text(encoding="utf-8-sig"))  # -sig: Notepad may add a BOM
    except tomllib.TOMLDecodeError as e:
        raise _bad(
            f"ck.toml is not valid TOML: {e}",
            "Fix the line it names, or delete ck.toml and run: ck init <competition-name>",
        ) from e
    comp = data.get("competition")
    if not isinstance(comp, str) or not comp:
        raise _bad("ck.toml needs a competition name.", 'Add a line like: competition = "titanic"')
    comp = check_slug(comp, "ck.toml")
    reserve = data.get("reserve", 0)
    if not isinstance(reserve, int) or isinstance(reserve, bool) or reserve < 0:
        raise _bad("reserve in ck.toml must be a whole number, 0 or more.", "Set for example: reserve = 1")
    allow = data.get("allow_submit", True)
    if not isinstance(allow, bool):
        raise _bad(
            f"allow_submit in ck.toml must be true or false without quotes, not {allow!r}.",
            "Write it like this: allow_submit = false",
        )
    check_nb = data.get("check_notebook", True)
    if not isinstance(check_nb, bool):
        raise _bad(
            "check_notebook in ck.toml must be true or false without quotes.",
            "Write it like this: check_notebook = true",
        )
    top_level = {
        "competition",
        "reserve",
        "allow_submit",
        "check_notebook",
        "fill_queue",
        "output_file",
        "display_tz",
        "team",
        "state_dir",
        "demo",
    }
    for table in ("watch", "profile", "quota", "kernels"):
        section = data.get(table)
        misplaced = [k for k in section if k in top_level] if isinstance(section, dict) else []
        if misplaced:
            raise _bad(
                f"'{misplaced[0]}' in ck.toml is inside the [{table}] table, so ck can't see it.",
                f"Move the {misplaced[0]} line above the [{table}] line.",
            )
    tz = data.get("display_tz")
    if tz is not None and not isinstance(tz, str):
        raise _bad("display_tz in ck.toml must be text.", 'Write it like this: display_tz = "America/Chicago"')
    demo = data.get("demo", False)
    if not isinstance(demo, bool):
        raise _bad("demo in ck.toml must be true or false without quotes.", "Write it like this: demo = true")
    ck_values = userconf.read_tables(data, "ck.toml", "ck")
    if tz:
        ck_values["display_tz"] = tz
    user = user if user is not None else userconf.load_user()
    settings = userconf.resolve(ck_values, user, flags)
    try:
        overrides = check_overrides(data.get("profile", {}))
    except ValueError as e:
        raise _bad(str(e), "Fix the [profile] table in ck.toml. `ck profile` shows what each setting does.") from e
    return Config(
        competition=comp,
        root=root,
        reserve=reserve,
        allow_submit=allow,
        check_notebook=check_nb,
        fill_queue=str(data.get("fill_queue", "fill_queue.txt")),
        display_tz=str(settings["display_tz"][0]),
        output_file=str(data.get("output_file", "submission.csv")),
        team=str(data.get("team", "")),
        profile=overrides,
        state_dir_setting=str(data.get("state_dir", "")),
        demo=demo,
        ck_values=ck_values,
        settings=settings,
        user_path=user.path,
    )
