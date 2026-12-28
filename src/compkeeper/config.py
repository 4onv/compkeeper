# Copyright 2026 James Liebel
# Licensed under the Apache License, Version 2.0. See LICENSE.
"""ck.toml: the project settings. Found by walking up from the current folder."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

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
    watch_desktop: bool = False  # [watch] desktop: `ck watch` shows a desktop notification per result
    watch_webhook: str = ""  # [watch] webhook: `ck watch` posts each result there (a secret; never printed)

    @property
    def state_dir(self) -> Path:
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

# Only changes how times are shown. Stored times are always UTC. Example: "America/Chicago"
display_tz = "UTC"

# `ck watch` waits for your submissions to score and prints each result. It can also tell you elsewhere:
[watch]
desktop = false   # true: a desktop notification for each result
# webhook = "https://discord.com/api/webhooks/..."   # Discord or Slack. The URL is a password: keep this file private.

# ck reads the competition's rules itself (see them with: ck profile). Uncomment a line only to correct it.
[profile]
# direction = "lower"          # higher or lower scores are better
# picks = 1                    # how many final submissions you may select
# sample = "sample_submission.csv"   # which sample file applies, when there are several
# file_types = [".csv", ".zip"]      # file endings Kaggle accepts here
# kind = "simulation"          # file, notebook, simulation or no_leaderboard
"""


def _watch_settings(watch) -> tuple[bool, str]:
    """The [watch] table: desktop (true/false) and webhook (an https:// URL, kept secret)."""
    if not isinstance(watch, dict) or set(watch) - {"desktop", "webhook"}:
        raise UsageError("[watch] in ck.toml may only hold desktop and webhook.", "Fix the [watch] table in ck.toml.")
    desktop, webhook = watch.get("desktop", False), watch.get("webhook", "")
    if not isinstance(desktop, bool):
        raise UsageError("[watch] desktop must be true or false without quotes.", "Write it like this: desktop = true")
    if not isinstance(webhook, str) or (webhook and not webhook.startswith("https://")):
        raise UsageError(
            "[watch] webhook must be an https:// address.",
            'Copy the webhook URL from Discord or Slack: webhook = "https://..."',
        )
    return desktop, webhook


def write_default(root: Path, competition: str, output_file: str = "submission.csv") -> Path:
    path = root / CONFIG_NAME
    path.write_text(TEMPLATE.format(competition=competition, output_file=output_file), encoding="utf-8")
    return path


def find_root(start: Path) -> Path | None:
    for folder in [start, *start.parents]:
        if (folder / CONFIG_NAME).is_file():
            return folder
    return None


def load(start: Path) -> Config:
    root = find_root(start.resolve())
    if root is None:
        raise UsageError("No ck.toml found in this folder or above it.", "Run: ck init <competition-name>")
    try:
        data = tomllib.loads((root / CONFIG_NAME).read_text(encoding="utf-8-sig"))  # -sig: Notepad may add a BOM
    except tomllib.TOMLDecodeError as e:
        raise UsageError(
            f"ck.toml is not valid TOML: {e}",
            "Fix the line it names, or delete ck.toml and run: ck init <competition-name>",
        ) from e
    comp = data.get("competition")
    if not isinstance(comp, str) or not comp:
        raise UsageError("ck.toml needs a competition name.", 'Add a line like: competition = "titanic"')
    reserve = data.get("reserve", 0)
    if not isinstance(reserve, int) or isinstance(reserve, bool) or reserve < 0:
        raise UsageError("reserve in ck.toml must be a whole number, 0 or more.", "Set for example: reserve = 1")
    allow = data.get("allow_submit", True)
    if not isinstance(allow, bool):
        raise UsageError(
            f"allow_submit in ck.toml must be true or false without quotes, not {allow!r}.",
            "Write it like this: allow_submit = false",
        )
    check_nb = data.get("check_notebook", True)
    if not isinstance(check_nb, bool):
        raise UsageError(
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
    }
    for table in ("watch", "profile"):
        section = data.get(table)
        misplaced = [k for k in section if k in top_level] if isinstance(section, dict) else []
        if misplaced:
            raise UsageError(
                f"'{misplaced[0]}' in ck.toml is inside the [{table}] table, so ck can't see it.",
                f"Move the {misplaced[0]} line above the [{table}] line.",
            )
    desktop, webhook = _watch_settings(data.get("watch", {}))
    try:
        overrides = check_overrides(data.get("profile", {}))
    except ValueError as e:
        raise UsageError(
            str(e), "Fix the [profile] table in ck.toml. `ck profile` shows what each setting does."
        ) from e
    return Config(
        competition=comp,
        root=root,
        reserve=reserve,
        allow_submit=allow,
        check_notebook=check_nb,
        fill_queue=str(data.get("fill_queue", "fill_queue.txt")),
        display_tz=str(data.get("display_tz", "UTC")),
        output_file=str(data.get("output_file", "submission.csv")),
        team=str(data.get("team", "")),
        profile=overrides,
        watch_desktop=desktop,
        watch_webhook=webhook,
    )
