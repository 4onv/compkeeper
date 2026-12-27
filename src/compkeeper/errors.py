# Copyright 2026 James Liebel
# Licensed under the Apache License, Version 2.0. See LICENSE.
"""Errors that always say what to do next, and the exit code they map to."""

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_AUTH = 3
EXIT_LIMIT = 4
EXIT_API = 5


class CkError(Exception):
    """Base error. `fix` is the command or action that resolves it."""

    exit_code = EXIT_USAGE
    code = "usage"
    # True when we KNOW Kaggle did not accept a submit. Only then may a submit be retried.
    definite = True

    def __init__(self, message: str, fix: str = ""):
        super().__init__(message)
        self.message = message
        self.fix = fix

    def __str__(self) -> str:
        return self.message + (f"\n  Fix: {self.fix}" if self.fix else "")

    def to_dict(self) -> dict:
        return {"code": self.code, "exit": self.exit_code, "message": self.message, "fix": self.fix}


class UsageError(CkError):
    exit_code = EXIT_USAGE
    code = "usage"


class AuthError(CkError):
    """Not logged in to Kaggle, or has not joined the competition."""

    exit_code = EXIT_AUTH
    code = "auth"


class LimitError(CkError):
    """Daily submission limit (or the reserve) reached."""

    exit_code = EXIT_LIMIT
    code = "limit"


class ApiError(CkError):
    """Kaggle (or the network) failed."""

    exit_code = EXIT_API
    code = "api"

    def __init__(self, message: str, fix: str = "", definite: bool = False, status: int | None = None):
        super().__init__(message, fix)
        self.status = status  # HTTP status when there was one
        self.definite = definite  # False: timeout / connection / 5xx, so Kaggle may have accepted it
