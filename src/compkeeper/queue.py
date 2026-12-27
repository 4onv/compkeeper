# Copyright 2026 James Liebel
# Licensed under the Apache License, Version 2.0. See LICENSE.
"""Parser for the `ck fill` queue file.

One entry per line:

    path/to/predictions.csv | my message
    -k owner/notebook -v 3 | my code-competition message
    -k owner/notebook -v 3 -f output.csv | message with a custom output file name
    once path/to/special.csv | sent at most one time, ever

Lines starting with # and blank lines are ignored. Normal lines are used at
most once per UTC day. Lines starting with `once ` are used at most once ever.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from .errors import UsageError

EXAMPLE = "Example line: preds/day1.csv | day 1 baseline"


@dataclass
class Entry:
    message: str
    file: str | None = None  # file competitions
    kernel: str | None = None  # code competitions: owner/notebook
    version: int | None = None
    output_file: str = "submission.csv"  # code competitions: file the notebook writes
    once: bool = False
    line_no: int = 0
    line_id: str = ""  # stable id of the line text (used in idempotency keys)

    def describe(self) -> str:
        if self.kernel:
            return f"notebook {self.kernel} v{self.version}"
        return str(self.file)


def parse_line(text: str, line_no: int = 0) -> Entry:
    target, sep, message = text.partition("|")
    message = message.strip()
    if not sep or not message:
        raise UsageError(f"Queue line {line_no}: needs ' | message' after the file or notebook.", EXAMPLE)
    words = target.split()
    once = bool(words) and words[0] == "once"
    if once:
        words = words[1:]
    if not words:
        raise UsageError(f"Queue line {line_no}: nothing to submit before the '|'.", EXAMPLE)
    if words[0] == "-k":
        opts: dict[str, str] = {}
        rest = words
        while rest:
            if len(rest) < 2 or rest[0] not in ("-k", "-v", "-f"):
                raise UsageError(
                    f"Queue line {line_no}: could not read '{' '.join(rest)}'.",
                    "Code-competition lines look like: -k owner/notebook -v 3 | message",
                )
            opts[rest[0]], rest = rest[1], rest[2:]
        if "-v" not in opts or not opts["-v"].isdigit() or "/" not in opts["-k"]:
            raise UsageError(
                f"Queue line {line_no}: needs -k owner/notebook and a numeric -v version.",
                "Example line: -k alice/my-notebook -v 3 | first try",
            )
        return Entry(
            message,
            kernel=opts["-k"],
            version=int(opts["-v"]),
            output_file=opts.get("-f", "submission.csv"),
            once=once,
            line_no=line_no,
        )
    if len(words) != 1:
        raise UsageError(
            f"Queue line {line_no}: file names with spaces are not supported.", "Rename the file so it has no spaces."
        )
    return Entry(message, file=words[0], once=once, line_no=line_no)


def load_queue(path: Path) -> list[Entry]:
    if not path.is_file():
        raise UsageError(
            f"Queue file not found: {path}",
            "Create it (one 'file.csv | message' per line) or set fill_queue in ck.toml.",
        )
    entries: list[Entry] = []
    seen: dict[str, int] = {}
    for n, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        entry = parse_line(line, n)
        norm = " ".join(line.split())
        seen[norm] = seen.get(norm, 0) + 1  # identical lines get separate ids
        entry.line_id = hashlib.sha1(f"{norm}#{seen[norm]}".encode()).hexdigest()[:16]
        entries.append(entry)
    return entries
