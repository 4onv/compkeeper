# Copyright 2026 James Liebel
# Licensed under the Apache License, Version 2.0. See LICENSE.
"""MCP server (stdio): lets an AI agent use ck. Installed with compkeeper.

Same guards as the CLI. `submit` without confirm=true only returns the plan.
"""

from __future__ import annotations

import sys
from pathlib import Path

from . import SCHEMA, core
from .cli import make_context
from .config import find_root
from .errors import CkError, UsageError


def _server_class():
    try:  # mcp 2.x
        from mcp.server.mcpserver import MCPServer

        return MCPServer
    except ImportError:
        pass
    try:  # mcp 1.x
        from mcp.server.fastmcp import FastMCP

        return FastMCP
    except ImportError as e:
        raise UsageError(
            f"The MCP server needs the 'mcp' package, and it could not be loaded ({e}).",
            'Run: pip install -U compkeeper "mcp>=1.22". The other ck commands work without it.',
        ) from e


def build_tools(root: Path, adapter=None) -> dict:
    """The tool functions, as plain callables (also used by the tests)."""

    def run(command: str, fn):
        try:
            ctx = make_context(root, adapter)
        except CkError as e:  # no ck.toml, or a broken one: say where the server looked
            error = e.to_dict()
            if find_root(root) is None:
                error["fix"] = (
                    f"The MCP server looked in {root} and the folders above it. Start it with --dir set to your "
                    "competition folder (the one with ck.toml), or create one there with: ck init <competition-name>"
                )
            return {"schema": SCHEMA, "ok": False, "command": command, "error": error}
        try:
            return {"schema": SCHEMA, "ok": True, "command": command, **fn(ctx)}
        except CkError as e:  # tell the agent the fix instead of crashing the server
            return {"schema": SCHEMA, "ok": False, "command": command, "error": e.to_dict()}
        finally:
            ctx.store.close()

    def status() -> dict:
        """Slots used/left today, reset time, pending scores, GPU/TPU quota."""
        return run("status", core.status)

    def subs(sync: bool = False) -> dict:
        """List recent submissions and scores. sync=true also records new scores in the history."""
        return run("subs", lambda c: core.subs(c, sync))

    def lb_snap(depth: int = 100) -> dict:
        """Save a leaderboard snapshot now (history Kaggle does not keep)."""
        return run("lb snap", lambda c: core.lb_snap(c, depth))

    def lb_history(top: int = 10) -> dict:
        """Your rank/score over time and the gap to #1 and #top."""
        return run("lb history", lambda c: core.lb_history(c, top))

    def check_submission(file: str, refresh: bool = False) -> dict:
        """Check a file against the competition's sample submission. Sends nothing.
        The file must be inside the project folder. refresh=true downloads the sample again."""
        return run("check", lambda c: core.check_file(c, file, refresh=refresh))

    def fill_plan() -> dict:
        """What `ck fill` would send today from the queue file. Sends nothing."""
        return run("fill plan", lambda c: core.fill(c, confirm=False))

    def submit(
        message: str,
        file: str = "",
        kernel: str = "",
        version: int | None = None,
        output_file: str = "",
        confirm: bool = False,
        by: str = "mcp-agent",
        again: bool = False,
    ) -> dict:
        """Submit once, safely. Without confirm=true it returns the plan only. With confirm=true it sends,
        after re-checking the live daily limit, the reserve, the file and that it was not sent before.
        The file must be inside the project folder. For code competitions pass kernel and version (1 or more).
        Re-running the same notebook version is a new submission: pass again=true. All other guards still apply."""
        return run(
            "submit",
            lambda c: core.submit(
                c, file or None, message, kernel or None, version, output_file or None, by, confirm, again
            ),
        )

    def log(limit: int = 20) -> dict:
        """Who submitted what and when, with the result."""
        return run("log", lambda c: core.log(c, limit))

    return {f.__name__: f for f in (status, subs, lb_snap, lb_history, check_submission, fill_plan, submit, log)}


def serve(root: Path, adapter=None) -> None:
    """Run the stdio server until the client closes it. Only MCP messages go to stdout; notes go to stderr."""
    root = root.resolve()
    server = _server_class()("compkeeper")
    for fn in build_tools(root, adapter).values():
        server.tool()(fn)
    if find_root(root) is None:
        print(
            f"compkeeper: no ck.toml in {root} or above it. Tools will answer with an error until the server "
            "is started with --dir <your competition folder>.",
            file=sys.stderr,
        )
    server.run()
