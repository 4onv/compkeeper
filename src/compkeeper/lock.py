# Copyright 2026 James Liebel
# Licensed under the Apache License, Version 2.0. See LICENSE.
"""A tiny cross-process file lock (standard library only), so two ck runs never submit at the same time."""

from __future__ import annotations

import sys
import time
from contextlib import contextmanager
from pathlib import Path

from .errors import UsageError

if sys.platform == "win32":
    import msvcrt

    def _try_lock(f) -> None:
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)

    def _unlock(f) -> None:
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _try_lock(f) -> None:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(f) -> None:
        fcntl.flock(f, fcntl.LOCK_UN)


@contextmanager
def try_lock(path: Path):
    """Hold `path` if no one else does. Yields True if we got it, False if another process holds it (no waiting)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a+b")  # noqa: SIM115 (closed in finally)
    try:
        try:
            _try_lock(f)
        except OSError:
            yield False
            return
        try:
            yield True
        finally:
            try:
                _unlock(f)
            except OSError:
                pass
    finally:
        f.close()


@contextmanager
def file_lock(path: Path, timeout: float = 60.0):
    """Hold an exclusive lock on `path` for the duration of the `with` block."""
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a+b")  # noqa: SIM115 (closed in finally)
    try:
        deadline = time.monotonic() + timeout
        while True:
            try:
                _try_lock(f)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise UsageError(
                        "Another ck command is submitting right now.",
                        "Wait a minute and run the command again (lock file: " + str(path) + ").",
                        id="submit.busy",
                    ) from None
                time.sleep(0.2)
        try:
            yield
        finally:
            try:
                _unlock(f)
            except OSError:
                pass
    finally:
        f.close()
