# Copyright 2026 James Liebel
# Licensed under the Apache License, Version 2.0. See LICENSE.
"""MCP server (stdio): lets an AI agent use ck. Installed with compkeeper.

Same guards as the CLI. `submit` without confirm=true only returns the plan.
"""

# No `from __future__ import annotations` here: the MCP library reads the real parameter types.
import functools
import inspect
import json
import sys
from pathlib import Path

from . import SCHEMA, core
from . import kernels as kernels_mod
from . import monitor as monitor_mod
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


# Each MCP tool and the `ck` command it matches. Same core function, same guards, same JSON.
CLI_COMMAND = {
    "status": "status",
    "profile": "profile",
    "subs": "subs",
    "lb_snap": "lb snap",
    "lb_history": "lb history",
    "check_submission": "check",
    "fill_plan": "fill",
    "submit": "submit",
    "log": "log",
    "watch": "watch",  # the tool is `ck watch --once`: one check, no waiting
    "recap": "recap",
    "picks": "picks",
    "monitor": "watch",  # the tool is `ck watch --state`: the saved state and alerts after a cursor
    "quota": "quota",
    "kernels": "kernels",
    "doctor": "doctor",
}

# Hints for MCP clients, per tool: (title, read_only, talks_to_kaggle).
# Only submit changes anything on Kaggle; lb_snap writes only to the local history in .ck/.
# No tool deletes anything, and submit is idempotent: the same content is never sent twice.
HINTS = {
    "status": ("Submission budget today", True, True),
    "profile": ("Competition rules and settings", True, True),
    "subs": ("List submissions and scores", True, True),
    "lb_snap": ("Save a leaderboard snapshot", False, True),
    "lb_history": ("Rank and score over time", True, False),
    "check_submission": ("Check a file before submitting", True, True),
    "fill_plan": ("Preview the fill queue", True, True),
    "submit": ("Submit safely (plan, then confirm)", False, True),
    "log": ("Audit log of submits", True, False),
    "watch": ("Check for new results", False, True),
    "recap": ("Daily summary", False, True),
    "picks": ("Suggest final picks", True, True),
    "monitor": ("What changed and what's allowed now", False, True),
    "quota": ("GPU and TPU hours left", True, True),
    "kernels": ("Notebook runs: status, logs, outputs", False, True),
    "doctor": ("Check the setup", True, True),
}
NOT_IDEMPOTENT = {
    "lb_snap",
    "watch",
    "recap",
    "monitor",
    "kernels",
}  # each call adds to the local history (and may report new things)

RETURNS = (
    'Returns JSON: {"schema": "ck/1", "ok": true, "command": ..., ...fields}. '
    'On a problem: {"ok": false, "error": {"code", "message", "fix"}}; "fix" says what to do next.'
)


# Shown to the model when a client connects, before it picks any tool.
INSTRUCTIONS = """compkeeper (ck) runs one Kaggle competition safely: the one in ck.toml in the --dir folder.
Start a session with recap. Every competition differs: read profile once.
submit is two steps: call it without confirm to get the plan; pass confirm=true only after the person agrees.
After a submit or a notebook push, call monitor every few minutes with since=<last cursor>. While its state is
fresh it makes no Kaggle call; allowed_now says if a submit or GPU run is OK now. Near the deadline, use picks.
Do not edit ck.toml (reserve, allow_submit, [profile]): those are the person's controls.
On a problem the result is an error with error.id, error.message and error.fix: do the fix (doctor helps)."""


def _as_tool_result(fn):
    """Wrap a tool so a ck error comes back as an MCP tool error (isError true), with ck's JSON kept as the body."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        result = fn(*args, **kwargs)
        if result.get("ok") is not False:
            return result
        from mcp.types import CallToolResult, TextContent

        text = json.dumps(result, indent=2)
        return CallToolResult(content=[TextContent(type="text", text=text)], structuredContent=result, isError=True)

    return wrapper


def build_tools(root: Path, adapter=None) -> dict:
    """The tool functions, as plain callables (also used by the tests)."""
    from typing import Annotated

    from pydantic import Field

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
        """Show today's submission budget for the competition in ck.toml. Reads only.

        Use it first, before deciding whether to submit, and to see when the daily count resets.
        Fields: used_today, daily_limit, reserve (slots kept for the person), slots_usable_now
        (what submit/fill may still use), reset_utc and seconds_to_reset (Kaggle resets at 00:00 UTC),
        pending_scores, quota (GPU/TPU hours used/left, or null), last_lb_snapshot_utc, allow_submit.
        {RETURNS}
        Example: status() -> {"slots_usable_now": 2, "reset_utc": "2026-12-28T00:00:00Z", ...}"""
        return run("status", core.status)

    def profile(
        refresh: Annotated[
            bool,
            Field(
                description="true: read the competition's details, pages, data file list and leaderboard from "
                "Kaggle again (read-only). false (default): use what ck saved at `ck init` (re-read weekly)."
            ),
        ] = False,
    ) -> dict:
        """What kind of competition this is and what its rules are, as ck detected them. Reads only.

        Use it when you start working on a competition, before planning submissions, because every
        competition differs: file upload, notebook (code competition), simulation (agents ranked by
        rating) or no leaderboard; higher or lower scores better; how many final picks; which sample
        file and file types are accepted; the notebook output file and run-time limits; deadlines.
        Each value in profile.source says where it came from (ck.toml, api, page, leaderboard, default).
        A person corrects a wrong value in the [profile] table of ck.toml; agents should tell the person
        instead of editing ck.toml. profile.notes lists anything ck could not tell.
        Fields: profile (kind, direction, metric, daily_limit, lifetime_cap, picks, team_size, final_deadline,
        merger_deadline, entry_deadline, late_submissions, sample, file_types, output_file, inference_api,
        runtime_limit_min, internet, gpu, score_kind, source, notes), output_file_sent, overrides.
        {RETURNS}
        Example: profile() -> {"profile": {"kind": "file", "direction": "lower", "picks": 2, ...}}"""
        return run("profile", lambda c: core.profile(c, refresh))

    def subs(
        sync: Annotated[
            bool,
            Field(
                description="true: also record newly scored submissions in the local history and settle "
                "submits whose outcome was unclear. false (default): just list."
            ),
        ] = False,
        limit: Annotated[int, Field(description="How many recent submissions to return (default 20).", ge=1)] = 20,
    ) -> dict:
        """List your recent Kaggle submissions with their status and scores, newest first. Reads Kaggle only.

        Use it to see how a submission scored, or with sync=true after a submit that timed out.
        Each item: ref, date_utc, description, file, status (pending/complete/error), outcome (pending, scored,
        failed, replaced = replaced by the private rerun, done = finished with no score), public_score,
        private_score, error. Also: total, direction, best (best public score so far, by the competition's
        direction; null if the direction is unknown), new_events (scores recorded by sync), reconciled.
        {RETURNS}
        Example: subs(limit=5)"""
        return run("subs", lambda c: core.subs(c, sync, limit))

    def lb_snap(
        depth: Annotated[
            int, Field(description="How many leaderboard rows to save, from rank 1 (default 100).", ge=1)
        ] = 100,
    ) -> dict:
        """Save a snapshot of the public leaderboard now, in the local history (Kaggle keeps no history).

        Use it once a day (or after a submission scores) so lb_history has points to compare.
        Changes nothing on Kaggle; it writes only to .ck/state.db. One snapshot per minute at most.
        Fields: new_snapshot, taken_utc, rows_saved, your_rank, your_score, top_score, note.
        {RETURNS}
        Example: lb_snap(depth=200)"""
        return run("lb snap", lambda c: core.lb_snap(c, depth))

    def lb_history(
        top: Annotated[
            int, Field(description="Compare with the score at this rank, e.g. 10 for the top-10 line.", ge=1)
        ] = 10,
    ) -> dict:
        """Your rank and score over time from saved snapshots, with the gap to rank 1 and to rank `top`.

        Use it to see whether you are gaining or losing ground. Reads only the local history (save
        snapshots with lb_snap first). Each snapshot: taken_utc, your_rank, your_score, top1_score,
        topn_score, gap_to_top1, gap_to_topn (gap = top score minus yours; positive = they are ahead).
        {RETURNS}
        Example: lb_history(top=10)"""
        return run("lb history", lambda c: core.lb_history(c, top))

    def check_submission(
        file: Annotated[
            str,
            Field(
                description="Path to the predictions file, relative to the competition folder (or absolute "
                "inside it). Example: preds/day1.csv"
            ),
        ],
        refresh: Annotated[
            bool, Field(description="true: download the sample submission again instead of using the cache.")
        ] = False,
    ) -> dict:
        """Check a predictions file against the competition's sample submission. Sends nothing.

        Use it before submit to catch a wrong file early (submit runs the same check itself).
        Checks: the file exists, is not empty and is inside the competition folder; the file type matches
        the sample; for CSV samples, the same columns (any order and case) and row count. Kaggle
        credential files are always refused. Fields: ok, problems (list), notes, fix.
        {RETURNS}
        Example: check_submission(file="preds/day1.csv")"""
        return run("check", lambda c: core.check_file(c, file, refresh=refresh))

    def fill_plan() -> dict:
        """Show what `ck fill` would send today from the person's queue file. Sends nothing.

        Use it to preview the queue (fill_queue.txt in the competition folder). Agents cannot run the
        fill itself; to send one entry, call submit. Fields: slots_usable_now, entries (line, target,
        message, and what would happen to it), error.
        {RETURNS}
        Example: fill_plan()"""
        return run("fill plan", lambda c: core.fill(c, confirm=False))

    def submit(
        message: Annotated[
            str, Field(description="Short description saved with the submission on Kaggle, e.g. 'lgbm v3 seed 2'.")
        ],
        file: Annotated[
            str,
            Field(
                description="File competitions: path to the predictions file, relative to the competition "
                "folder. Leave empty for code competitions."
            ),
        ] = "",
        kernel: Annotated[
            str,
            Field(description="Code competitions: the notebook as owner/notebook-name, e.g. alice/my-notebook."),
        ] = "",
        version: Annotated[
            int | None, Field(description="Code competitions: the notebook version number, 1 or more.")
        ] = None,
        output_file: Annotated[
            str,
            Field(
                description="Code competitions: the file the notebook writes. Empty = output_file in ck.toml "
                "(usually submission.csv)."
            ),
        ] = "",
        confirm: Annotated[
            bool,
            Field(
                description="false (default): return the plan only, nothing is sent. true: really submit, "
                "after every guard passes."
            ),
        ] = False,
        by: Annotated[
            str, Field(description="Who is sending, saved in the audit log (see log). Default 'mcp-agent'.")
        ] = "mcp-agent",
        again: Annotated[
            bool,
            Field(
                description="true: allow sending the same file contents or notebook version again (e.g. a "
                "notebook re-run). All other guards still apply."
            ),
        ] = False,
    ) -> dict:
        """Submit one file or notebook version to the competition, safely. Two steps: plan, then confirm.

        Call it first without confirm to get the plan (slots used/left, file check, anything blocking).
        Then call again with confirm=true to send. Before sending ck re-reads the live daily count from
        Kaggle and refuses if it would use a reserved slot or go over the limit, if the file fails the
        check, if this exact content was already sent (unless again=true), if allow_submit = false in
        ck.toml, or if another ck is submitting. A timeout is kept as pending, never resent blindly.
        Fields: target, used_today, daily_limit, reserve, slots_left_after, check, result
        (dry_run, sent or skipped), ref, blocked (why it would not send), next.
        {RETURNS}
        Example: submit(message="baseline", file="preds/day1.csv") then the same with confirm=true.
        Code competition: submit(message="v3", kernel="alice/my-notebook", version=3, confirm=true)"""
        return run(
            "submit",
            lambda c: core.submit(
                c, file or None, message, kernel or None, version, output_file or None, by, confirm, again
            ),
        )

    def log(
        limit: Annotated[int, Field(description="How many recent entries to return (default 20).", ge=1)] = 20,
    ) -> dict:
        """The audit trail: every submit ck sent, refused or could not confirm, with who and when.

        Use it to see what was already sent today and by whom. Reads only the local history.
        Each event: time_utc, result (sent, failed, refused, unclear), by, message, target, ref, detail.
        {RETURNS}
        Example: log(limit=10)"""
        return run("log", lambda c: core.log(c, limit))

    def watch() -> dict:
        """Check once whether any of your submissions finished since the last check, and what happened.

        Use it after a submit, instead of polling subs: call it again later (every few minutes for files,
        every 10 to 30 minutes for notebooks) until pending is 0. It never waits and never notifies anyone;
        desktop and webhook messages are only for the `ck watch` command. Reads Kaggle; writes only the
        local history (so each result is reported once). The very first call only remembers what had
        already finished (first_check true, events empty).
        Fields: events (each: ref, description, outcome = scored / failed / replaced / done, public_score,
        private_score, error, new_best, text = one plain sentence to show the person), pending,
        pending_submissions, checks, first_check, stopped.
        {RETURNS}
        Example: watch() -> {"events": [{"outcome": "scored", "public_score": 0.81, "new_best": true,
        "text": "Scored: 'lgbm v3' public 0.81 (your new best; higher is better)"}], "pending": 0}"""
        return run("watch", lambda c: core.watch(c, once=True))

    def recap(
        snap: Annotated[
            bool,
            Field(
                description="true (default): also save a leaderboard snapshot so the rank is current. false: use "
                "the last saved snapshot (no leaderboard read)."
            ),
        ] = True,
    ) -> dict:
        """The day on one screen: slots used and usable, new results since the last recap, best so far,
        rank change, and deadline countdown.

        Use it at the start of a session or once a day to decide what to do next. Reads Kaggle; writes only
        the local history (a snapshot if snap=true, and a note of this recap so the next one shows only
        what is new). The first recap covers the last 24 hours.
        Fields: used_today, daily_limit, reserve, slots_usable_now, seconds_to_reset, pending, new_results
        (submissions like in subs), direction, best, rank, rank_change (positive = moved up), rank_taken_utc,
        deadlines (name, utc, seconds_left), notes, first_recap, since_utc.
        {RETURNS}
        Example: recap() -> {"slots_usable_now": 3, "new_results": [...], "rank": 41, "rank_change": 5,
        "deadlines": [{"name": "Final", "seconds_left": 604800}]}"""
        return run("recap", lambda c: core.recap(c, snap))

    def picks() -> dict:
        """Suggest which submissions to choose for the final (private leaderboard) score. Reads only.

        Use it in the last days of a competition. The best is judged by the mean of repeat reads (the same
        file or notebook version scored more than once), with the spread shown; the hedge is the
        near-best submission whose predictions disagree most with the best. Kaggle has no API to choose
        final submissions: give the person how_to_select and the suggested descriptions and dates; never
        claim the picks were made. Needs the score direction (see profile); if it is unknown the error's fix
        says how the person sets it.
        Fields: picks_allowed, direction, suggested (each: ref, description, date_utc, mean, reads, spread,
        why, selected_now), noise_band, selected_now (refs chosen on Kaggle now), already_selected,
        groups (top 10 by mean), how_to_select, note.
        {RETURNS}
        Example: picks() -> {"suggested": [{"description": "blend v7", "mean": 0.912, "reads": 3,
        "why": "best mean score over 3 reads"}, {"description": "catboost v2", "why": "near the best and its
        predictions differ most (difference 0.041)"}], "how_to_select": "Open https://..."}"""
        return run("picks", lambda c: core.picks(c))

    def monitor(
        since: Annotated[
            int | None,
            Field(description="Alert cursor from your last monitor call; only newer alerts come back. Omit at first."),
        ] = None,
        max_age: Annotated[
            int | None,
            Field(description="Seconds the saved state counts as fresh (default 900). Older: one check first.", ge=0),
        ] = None,
        refresh: Annotated[bool, Field(description="true: check Kaggle now, however fresh the state is.")] = False,
        limit: Annotated[int, Field(description="At most this many alerts (default 20, max 100).", ge=1)] = 20,
    ) -> dict:
        """What changed since your last call, and what you may do now, for this competition and your notebooks.

        Use it instead of polling status, subs or kernels: while the saved state is fresh (a `ck watch` or
        `ck service` keeps it fresh) it makes no Kaggle call at all. Pass since=<cursor> from the previous answer
        to get only new alerts. Alert types: submission.scored/failed/replaced/done, kernel.queued/running/
        complete/error/cancelled/queued_long/secret, quota.low, quota.reset, deadline.
        Fields: as_of, age_s, fresh, checked_now, phase, slots (used_today, daily_limit, usable_now, bound_by,
        reset_utc), pending_submissions, kernels_active, quota, deadlines, allowed_now (submit: ok, usable,
        why_not, id; push: cpu/gpu/tpu each ok, hours_usable, sessions_free, why_not; final_picks_open),
        alerts (id, time_utc, type, text, ...), cursor, more (true: call again with since=cursor).
        {RETURNS}
        Example: monitor(since=41) -> {"allowed_now": {"submit": {"ok": true, ...}}, "alerts": [...], "cursor": 44}"""
        return run("monitor", lambda c: monitor_mod.view(c, since, max_age, refresh, limit))

    def quota() -> dict:
        """GPU and TPU hours left this week for the Kaggle account, after what running sessions hold and the
        person's reserve. Reads Kaggle once.

        Use it before pushing a notebook that needs a GPU or TPU. Per accelerator: total_hours, used_hours,
        held_hours (running or queued sessions), left_hours, reserve_hours, usable_hours, low, lasts_hours_at_this_pace,
        runs_out_before_reset, by_notebook (this week's hours per notebook ck saw). Also refresh_utc and
        seconds_to_refresh (the weekly reset). available is false when Kaggle gave no numbers.
        {RETURNS}
        Example: quota() -> {"gpu": {"usable_hours": 12.5, "low": false, ...}, "refresh_utc": "..."}"""
        return run("quota", core.quota)

    def kernels(
        track: Annotated[
            str,
            Field(description="Start watching this notebook first: owner/notebook or owner/notebook/vN. Optional."),
        ] = "",
        check: Annotated[
            bool, Field(description="true (default): ask Kaggle about runs still queued or running. false: saved only.")
        ] = True,
    ) -> dict:
        """Your notebook runs: tracked versions, queued or running or ended, with logs and outputs fetched.

        Use it after you push a notebook version (pass track="owner/notebook") and to see why a run failed.
        When a run ends, ck saves its log (with secrets masked) and the outputs matching [kernels] fetch under
        .ck/kernels/<owner>__<notebook>/v<N>/. ck never cancels, deletes or pushes a notebook.
        Each kernel: ref, version, status (unknown, queued, running, complete, error, cancelled, missing),
        accelerator, queued_for_s, running_for_s, runtime_s, failure, fetched_dir, errors, secrets, url.
        Also: alerts (what changed in this check), discovered (your recent runs ck started watching), total.
        {RETURNS}
        Example: kernels(track="alice/my-notebook") -> {"kernels": [{"status": "queued", ...}], ...}"""

        def go(c):
            out = kernels_mod.track(c, track) if track else None
            listing = kernels_mod.listing(c, check)
            return {**listing, "tracked_now": out}

        return run("kernels", go)

    def doctor() -> dict:
        """Check the setup: packages, ck.toml, Kaggle login, joined and rules accepted, user.toml, the timer
        (ck service), the state folder and the clock. Reads Kaggle at most once. Changes nothing.

        Use it when a tool keeps failing or before a person's first session. Fields: status (ok, warn, fail),
        checks (each: check, status, detail, fix). Do the fix lines, or tell the person what they say.
        {RETURNS}
        Example: doctor() -> {"status": "warn", "checks": [{"check": "service", "status": "warn", ...}]}"""
        from . import doctor as doctor_mod

        try:
            ctx = make_context(root, adapter)
        except CkError:
            ctx = None
        try:
            return {"schema": SCHEMA, "ok": True, "command": "doctor", **doctor_mod.run(ctx)}
        finally:
            if ctx is not None:
                ctx.store.close()

    tools = (
        status,
        profile,
        subs,
        lb_snap,
        lb_history,
        check_submission,
        fill_plan,
        submit,
        log,
        watch,
        recap,
        picks,
        monitor,
        quota,
        kernels,
        doctor,
    )
    for fn in tools:
        fn.__doc__ = inspect.cleandoc(fn.__doc__).replace("{RETURNS}", RETURNS)
    return {f.__name__: f for f in tools}


def build_server(root: Path, adapter=None):
    """The MCP server with every tool registered (not started)."""
    from mcp.types import ToolAnnotations

    server = _server_class()("compkeeper", instructions=INSTRUCTIONS)
    for name, fn in build_tools(root, adapter).items():
        title, read_only, kaggle = HINTS[name]
        hints = ToolAnnotations(
            title=title,
            readOnlyHint=read_only,
            destructiveHint=False,
            idempotentHint=name not in NOT_IDEMPOTENT,
            openWorldHint=kaggle,
        )
        server.tool(title=title, annotations=hints)(_as_tool_result(fn))
    return server


def serve(root: Path, adapter=None) -> None:
    """Run the stdio server until the client closes it. Only MCP messages go to stdout; notes go to stderr."""
    root = root.resolve()
    server = build_server(root, adapter)
    if find_root(root) is None:
        print(
            f"compkeeper: no ck.toml in {root} or above it. Tools will answer with an error until the server "
            "is started with --dir <your competition folder>.",
            file=sys.stderr,
        )
    server.run()
