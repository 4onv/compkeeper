# Copyright 2026 James Liebel
# Licensed under the Apache License, Version 2.0. See LICENSE.
"""The commands as plain functions: they take a Context and return a dict.

The CLI and the MCP server both call these, so they behave identically.
"""

from __future__ import annotations

import csv
import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from . import queue as queue_mod
from .adapter import Adapter, Sample, Submission, read_csv_shape
from .config import Config
from .errors import ApiError, AuthError, CkError, LimitError, UsageError
from .store import Store
from .timeutil import iso, next_reset, utc_day, utcnow


@dataclass
class Context:
    cfg: Config
    adapter: Adapter
    store: Store
    now: Callable = utcnow
    cache: dict = field(default_factory=dict)

    def info(self):
        """Competition info, fetched once per command."""
        if "info" not in self.cache:
            self.cache["info"] = self.adapter.comp_info(self.cfg.competition)
        return self.cache["info"]


def _short_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _file_hash(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()[:16]


# ---------------------------------------------------------------------------
# init / status / subs
# ---------------------------------------------------------------------------
def init_check(ctx: Context) -> dict:
    """Used by `ck init`: confirm login, that the competition exists and that you joined it."""
    info = ctx.adapter.comp_info(ctx.cfg.competition)
    if not info.joined:
        raise AuthError(
            f"You have not joined '{info.slug}' yet.",
            f"Open https://www.kaggle.com/competitions/{info.slug}, click 'Join Competition', "
            f"then run: ck init {info.slug}",
        )
    return {
        "competition": info.slug,
        "title": info.title,
        "daily_limit": info.max_daily,
        "code_competition": info.code_only,
    }


def status(ctx: Context) -> dict:
    now = ctx.now()
    lim = ctx.adapter.limits(ctx.cfg.competition)
    subs = ctx.adapter.submissions(ctx.cfg.competition)
    quota = ctx.adapter.quota()
    reset = next_reset(now)
    usable = max(0, min(lim.limit - lim.used_today - ctx.cfg.reserve, lim.remaining_now))
    quota_dict = None
    if quota is not None:
        minute = iso(now)[:16]
        with ctx.store.db:
            ctx.store.db.execute(
                "INSERT OR IGNORE INTO quota_snapshot (taken_utc, taken_minute, gpu_used_h, gpu_total_h,"
                " tpu_used_h, tpu_total_h, refresh_utc) VALUES (?,?,?,?,?,?,?)",
                (
                    iso(now),
                    minute,
                    quota.gpu_used_h,
                    quota.gpu_total_h,
                    quota.tpu_used_h,
                    quota.tpu_total_h,
                    iso(quota.refresh) if quota.refresh else None,
                ),
            )
        quota_dict = {
            "gpu_used_hours": round(quota.gpu_used_h, 2),
            "gpu_total_hours": round(quota.gpu_total_h, 2),
            "gpu_left_hours": round(max(0.0, quota.gpu_total_h - quota.gpu_used_h), 2),
            "tpu_used_hours": round(quota.tpu_used_h, 2),
            "tpu_total_hours": round(quota.tpu_total_h, 2),
            "tpu_left_hours": round(max(0.0, quota.tpu_total_h - quota.tpu_used_h), 2),
            "refresh_utc": iso(quota.refresh) if quota.refresh else None,
        }
    last = ctx.store.db.execute(
        "SELECT taken_utc FROM lb_snapshot WHERE competition=? ORDER BY id DESC LIMIT 1", (ctx.cfg.competition,)
    ).fetchone()
    return {
        "competition": ctx.cfg.competition,
        "used_today": lim.used_today,
        "daily_limit": lim.limit,
        "reserve": ctx.cfg.reserve,
        "slots_usable_now": usable,
        "reset_utc": iso(reset),
        "seconds_to_reset": int((reset - now).total_seconds()),
        "pending_scores": sum(1 for s in subs if s.status == "pending"),
        "quota": quota_dict,
        "last_lb_snapshot_utc": last["taken_utc"] if last else None,
        "last_lb_snapshot_age_seconds": int((now - _parse(last["taken_utc"])).total_seconds()) if last else None,
        "allow_submit": ctx.cfg.allow_submit,
    }


def _parse(text: str):
    from .timeutil import parse_iso

    return parse_iso(text)


def _sub_dict(s: Submission) -> dict:
    return {
        "ref": s.ref,
        "date_utc": iso(s.date),
        "description": s.description,
        "file": s.file_name,
        "status": s.status,
        "public_score": s.public_score,
        "private_score": s.private_score,
        "error": s.error or None,
    }


def subs(ctx: Context, sync: bool = False, limit: int = 20) -> dict:
    items = ctx.adapter.submissions(ctx.cfg.competition)
    new_events = 0
    if sync:
        for s in items:
            if s.status == "pending":
                continue
            key = f"{s.ref}:{s.status}:{s.public_score}:{s.private_score}"
            if ctx.store.add_event(iso(ctx.now()), "score_seen", ctx.cfg.competition, _sub_dict(s), key):
                new_events += 1
    return {
        "competition": ctx.cfg.competition,
        "submissions": [_sub_dict(s) for s in items[:limit]],
        "total": len(items),
        "synced": sync,
        "new_events": new_events,
    }


# ---------------------------------------------------------------------------
# leaderboard snapshots and history
# ---------------------------------------------------------------------------
def _my_team(ctx: Context) -> str:
    if ctx.cfg.team:
        return ctx.cfg.team
    for s in ctx.adapter.submissions(ctx.cfg.competition):
        if s.team_name:
            return s.team_name
    return ""


def lb_snap(ctx: Context, depth: int = 100) -> dict:
    now = ctx.now()
    rows = ctx.adapter.leaderboard(ctx.cfg.competition, depth)
    if not rows:
        raise ApiError("Kaggle returned an empty leaderboard.", "Check the competition name, then try again later.")
    team = _my_team(ctx)
    mine = next((r for r in rows if team and r.team_name == team), None)
    with ctx.store.db:
        cur = ctx.store.db.execute(
            "INSERT OR IGNORE INTO lb_snapshot"
            " (competition, taken_utc, taken_minute, team, your_rank, your_score, n_rows)"
            " VALUES (?,?,?,?,?,?,?)",
            (
                ctx.cfg.competition,
                iso(now),
                iso(now)[:16],
                team or None,
                mine.rank if mine else None,
                mine.score if mine else None,
                len(rows),
            ),
        )
        new = cur.rowcount == 1
        if new:
            ctx.store.db.executemany(
                "INSERT INTO lb_row (snapshot_id, rank, team_name, score) VALUES (?,?,?,?)",
                [(cur.lastrowid, r.rank, r.team_name, r.score) for r in rows],
            )
    note = None
    if not team:
        note = 'Your team name is unknown (no submissions yet). Add team = "Your Name" to ck.toml.'
    elif mine is None:
        note = f"Your team '{team}' is not in the top {len(rows)}. Try: ck lb snap --depth {depth * 2}"
    return {
        "competition": ctx.cfg.competition,
        "new_snapshot": new,
        "taken_utc": iso(now),
        "rows_saved": len(rows),
        "your_rank": mine.rank if mine else None,
        "your_score": mine.score if mine else None,
        "top_score": rows[0].score,
        "note": note,
    }


def lb_history(ctx: Context, top: int = 10) -> dict:
    if top < 1:
        raise UsageError("--top must be 1 or more.", "Example: ck lb history --top 10")
    snaps = ctx.store.db.execute(
        "SELECT * FROM lb_snapshot WHERE competition=? ORDER BY taken_utc, id", (ctx.cfg.competition,)
    ).fetchall()
    out = []
    for s in snaps:
        first = ctx.store.db.execute(
            "SELECT score FROM lb_row WHERE snapshot_id=? ORDER BY rank, rowid LIMIT 1", (s["id"],)
        ).fetchone()
        nth = ctx.store.db.execute(
            "SELECT score FROM lb_row WHERE snapshot_id=? ORDER BY rank, rowid LIMIT 1 OFFSET ?", (s["id"], top - 1)
        ).fetchone()
        top1 = first["score"] if first else None
        topn = nth["score"] if nth else None
        mine = s["your_score"]
        out.append(
            {
                "taken_utc": s["taken_utc"],
                "your_rank": s["your_rank"],
                "your_score": mine,
                "top1_score": top1,
                "topn_score": topn,
                "gap_to_top1": None if mine is None or top1 is None else round(top1 - mine, 6),
                "gap_to_topn": None if mine is None or topn is None else round(topn - mine, 6),
            }
        )
    return {
        "competition": ctx.cfg.competition,
        "top_n": top,
        "snapshots": out,
        "gap_note": "gap = top score minus your score; positive means the top is higher",
    }


# ---------------------------------------------------------------------------
# pre-submit file check
# ---------------------------------------------------------------------------
def _sample(ctx: Context) -> Sample | None:
    """The sample_submission shape, downloaded once (read-only) and cached in .ck/."""
    cache = ctx.cfg.state_dir / f"sample_{ctx.cfg.competition}.json"
    if cache.is_file():
        try:
            d = json.loads(cache.read_text(encoding="utf-8"))
            return Sample(d["columns"], d["n_rows"]) if d else None
        except (ValueError, KeyError):
            pass
    sample = ctx.adapter.sample(ctx.cfg.competition)
    ctx.cfg.state_dir.mkdir(parents=True, exist_ok=True)
    cache.write_text(
        json.dumps({"columns": sample.columns, "n_rows": sample.n_rows} if sample else None), encoding="utf-8"
    )
    return sample


def check_file(ctx: Context, file: str) -> dict:
    """Does this file look like a valid submission? Never raises for a bad file; reports problems."""
    path = _resolve(ctx, file)
    problems: list[str] = []
    notes: list[str] = []
    if not path.is_file():
        problems.append(f"File not found: {file}")
    elif path.stat().st_size == 0:
        problems.append(f"File is empty: {file}")
    else:
        info = ctx.info()
        if info.code_only:
            notes.append("Code competition: submit a notebook with -k/-v; no file check is possible.")
        elif path.suffix.lower() != ".csv":
            notes.append("Only .csv files are compared with the sample submission; other types are not checked.")
        else:
            sample = _sample(ctx)
            if sample is None:
                notes.append(
                    "This competition has no sample_submission.csv, so only 'exists and not empty' was checked."
                )
            else:
                got = read_csv_shape(path)
                if got is None:
                    problems.append("The CSV has no header row.")
                else:
                    if got.columns != sample.columns:
                        problems.append(f"Columns differ. Expected {sample.columns}, got {got.columns}.")
                    if got.n_rows != sample.n_rows:
                        problems.append(f"Row count differs. Expected {sample.n_rows}, got {got.n_rows}.")
    return {
        "file": file,
        "ok": not problems,
        "problems": problems,
        "notes": notes,
        "fix": "Fix the file so it matches the competition's sample_submission.csv, then run: ck check " + file
        if problems
        else None,
    }


def _resolve(ctx: Context, file: str) -> Path:
    p = Path(file)
    return p if p.is_absolute() else (Path.cwd() / p if (Path.cwd() / p).exists() else ctx.cfg.root / p)


# ---------------------------------------------------------------------------
# guarded submit (used by `ck submit`, `ck fill` and MCP)
# ---------------------------------------------------------------------------
def _live_slots(ctx: Context) -> tuple[int, int, int]:
    """(used, limit, usable) read live from Kaggle. usable respects reserve."""
    lim = ctx.adapter.limits(ctx.cfg.competition)
    usable = min(lim.limit - lim.used_today - ctx.cfg.reserve, lim.remaining_now)
    return lim.used_today, lim.limit, max(0, usable)


def _limit_error(ctx: Context, used: int, limit: int) -> LimitError:
    left = int((next_reset(ctx.now()) - ctx.now()).total_seconds())
    h, m = left // 3600, left % 3600 // 60
    if used >= limit:
        return LimitError(
            f"Daily limit reached: {used} of {limit} submissions used today.",
            f"Wait for the reset at 00:00 UTC (in {h}h {m:02d}m). Check with: ck status",
        )
    return LimitError(
        f"Only the reserved slots are left: {used} of {limit} used, reserve is {ctx.cfg.reserve}.",
        "Lower 'reserve' in ck.toml to use them, or wait for the reset at 00:00 UTC. Check with: ck status",
    )


def _pending_match(ctx: Context, key_row, message: str) -> bool:
    """After a crash: did Kaggle actually accept a submission with this message?"""
    since = _parse(key_row["created_utc"])
    return any(
        s.description == message and s.date >= since.replace(second=0)
        for s in ctx.adapter.submissions(ctx.cfg.competition)
    )


def _send(ctx: Context, entry: queue_mod.Entry, key: str, by: str) -> dict:
    """Send one submission. Every guard that must be live runs here, right before the call."""
    st = ctx.store
    existing = st.key_state(key)
    if existing is not None:
        if existing["state"] == "sent":
            return {"result": "skipped", "reason": "already_sent", "ref": existing["ref"]}
        if existing["state"] == "pending":
            if _pending_match(ctx, existing, entry.message):
                st.set_key(key, "sent", iso(ctx.now()))
                return {"result": "skipped", "reason": "already_sent", "ref": existing["ref"]}
            raise UsageError(
                "An earlier run of this submission stopped before Kaggle confirmed it, and it is not on Kaggle yet.",
                "Run: ck subs --sync. If it is still missing a few minutes later, re-run with --again.",
            )
        st.drop_key(key)  # state 'failed': safe to retry
    used, limit, usable = _live_slots(ctx)  # live re-check, right before sending
    if usable <= 0:
        err = _limit_error(ctx, used, limit)
        st.add_event(
            iso(ctx.now()),
            "submit_refused",
            ctx.cfg.competition,
            {"by": by, "message": entry.message, "reason": err.message},
        )
        raise err
    if not st.claim_key(key, ctx.cfg.competition, iso(ctx.now()), entry.message, by):
        return {"result": "skipped", "reason": "already_in_progress", "ref": None}
    try:
        if entry.kernel:
            ref = ctx.adapter.submit_code(
                ctx.cfg.competition, entry.kernel, entry.version or 0, entry.output_file, entry.message
            )
        else:
            ref = ctx.adapter.submit_file(ctx.cfg.competition, str(_resolve(ctx, entry.file or "")), entry.message)
    except CkError as e:  # Kaggle said no: safe to retry later
        st.set_key(key, "failed", iso(ctx.now()))
        st.add_event(
            iso(ctx.now()),
            "submit_failed",
            ctx.cfg.competition,
            {"by": by, "message": entry.message, "error": e.message},
        )
        raise
    # A crash before this point leaves the key 'pending'; the next run checks Kaggle before resending.
    st.set_key(key, "sent", iso(ctx.now()), ref)
    st.add_event(
        iso(ctx.now()),
        "submit_sent",
        ctx.cfg.competition,
        {
            "by": by,
            "message": entry.message,
            "target": entry.describe(),
            "ref": ref,
            "slots_left_after": max(0, usable - 1),
        },
    )
    return {"result": "sent", "ref": ref}


def _entry_from_args(file, kernel, version, output_file, message) -> queue_mod.Entry:
    if not message:
        raise UsageError("A message is required.", 'Add: -m "what this submission is"')
    if kernel:
        if not version:
            raise UsageError(
                "Code competitions need both a notebook and its version.",
                "Add: -v <version number> (the version shown after `kaggle kernels push`)",
            )
        return queue_mod.Entry(
            message, kernel=kernel, version=int(version), output_file=output_file or "submission.csv"
        )
    if not file:
        raise UsageError("Nothing to submit.", 'Give a file: ck submit preds.csv -m "message"')
    return queue_mod.Entry(message, file=file)


def _require_allowed(ctx: Context) -> None:
    if not ctx.cfg.allow_submit:
        raise UsageError(
            "Submitting is turned off in ck.toml (allow_submit = false).",
            "Set allow_submit = true in ck.toml to let ck submit.",
        )


def submit(
    ctx: Context,
    file: str | None,
    message: str,
    kernel: str | None = None,
    version: int | None = None,
    output_file: str | None = None,
    by: str = "cli",
    confirm: bool = False,
    again: bool = False,
) -> dict:
    """Guarded submit. Without confirm it only reports the plan."""
    entry = _entry_from_args(file, kernel, version, output_file, message)
    if entry.kernel:
        ident = f"{entry.kernel}@{entry.version}:{entry.output_file}"
        problems: list[str] = []
        check = {"ok": True, "problems": [], "notes": ["Code competition: no file check."]}
    else:
        check = check_file(ctx, entry.file or "")
        problems = check["problems"]
        ident = _file_hash(_resolve(ctx, entry.file or "")) if not problems else ""
    used, limit, usable = _live_slots(ctx)
    plan = {
        "competition": ctx.cfg.competition,
        "target": entry.describe(),
        "message": message,
        "by": by,
        "used_today": used,
        "daily_limit": limit,
        "reserve": ctx.cfg.reserve,
        "slots_left_after": max(0, usable - 1),
        "check": check,
        "confirmed": confirm,
    }
    if problems:
        raise UsageError("The file failed the pre-submit check: " + " ".join(problems), check["fix"])
    key = f"submit:{ctx.cfg.competition}:{ident}:{_short_hash(message)}"
    if again:
        key += f":again-{iso(ctx.now())}"
    if not confirm:
        if usable <= 0:
            plan["blocked"] = _limit_error(ctx, used, limit).to_dict()
        elif ctx.cfg.allow_submit is False:
            plan["blocked"] = {"message": "Submitting is turned off in ck.toml (allow_submit = false)."}
        plan["result"] = "dry_run"
        plan["next"] = "Add --yes (MCP: confirm=true) to send it."
        return plan
    _require_allowed(ctx)
    plan.update(_send(ctx, entry, key, by))
    return plan


# ---------------------------------------------------------------------------
# fill
# ---------------------------------------------------------------------------
def _fill_key(ctx: Context, e: queue_mod.Entry) -> str:
    if e.once:
        return f"fill-once:{ctx.cfg.competition}:{e.line_id}"
    return f"fill:{ctx.cfg.competition}:{utc_day(ctx.now())}:{e.line_id}"


def fill(ctx: Context, confirm: bool = False, by: str = "fill") -> dict:
    """Use today's unused slots from the queue file. Dry run unless confirm."""
    entries = queue_mod.load_queue(ctx.cfg.queue_path)
    used, limit, usable = _live_slots(ctx)
    plan: list[dict] = []
    slots = usable
    for e in entries:
        row = {"line": e.line_no, "target": e.describe(), "message": e.message, "once": e.once}
        key = _fill_key(ctx, e)
        state = ctx.store.key_state(key)
        if state is not None and state["state"] == "sent":
            row.update(action="skip", reason="already sent " + ("ever" if e.once else "today"))
        elif state is not None and state["state"] == "pending":
            row.update(action="skip", reason="an earlier run was interrupted; run: ck subs --sync, then ck fill again")
        elif e.file and not _resolve(ctx, e.file).is_file():
            row.update(action="skip", reason=f"file not found: {e.file}")
        elif slots <= 0:
            row.update(action="skip", reason="no free slot left today")
        else:
            problems = check_file(ctx, e.file)["problems"] if e.file else []
            if problems:
                row.update(action="skip", reason="failed file check: " + " ".join(problems))
            else:
                row.update(action="send")
                slots -= 1
        row["_key"] = key
        row["_entry"] = e
        plan.append(row)
    result = {
        "competition": ctx.cfg.competition,
        "dry_run": not confirm,
        "used_today": used,
        "daily_limit": limit,
        "reserve": ctx.cfg.reserve,
        "slots_usable_now": usable,
        "entries": [],
        "error": None,
    }
    if confirm:
        _require_allowed(ctx)
    stop = False
    for row in plan:
        e, key = row.pop("_entry"), row.pop("_key")
        if row["action"] == "send" and confirm and not stop:
            try:
                row.update(_send(ctx, e, key, by))
            except LimitError as err:  # slots ran out meanwhile: stop cleanly
                row.update(action="skip", reason=err.message)
                stop = True
            except CkError as err:
                row.update(action="failed", reason=err.message)
                result["error"] = err.to_dict()
                stop = True
        elif row["action"] == "send" and confirm and stop:
            row.update(action="skip", reason="stopped after an earlier problem")
        result["entries"].append(row)
    result["sent"] = sum(1 for r in result["entries"] if r.get("result") == "sent")
    result["planned"] = sum(1 for r in result["entries"] if r["action"] == "send")
    return result


# ---------------------------------------------------------------------------
# log / export
# ---------------------------------------------------------------------------
def log(ctx: Context, limit: int = 20) -> dict:
    kinds = ("submit_sent", "submit_failed", "submit_refused")
    rows = [e for e in ctx.store.events() if e["kind"] in kinds and e["competition"] == ctx.cfg.competition]
    out = [
        {
            "time_utc": e["ts_utc"],
            "result": e["kind"].replace("submit_", ""),
            "by": e["data"].get("by"),
            "message": e["data"].get("message"),
            "target": e["data"].get("target"),
            "ref": e["data"].get("ref"),
            "detail": e["data"].get("error") or e["data"].get("reason"),
        }
        for e in rows
    ]
    return {"competition": ctx.cfg.competition, "events": out[-limit:], "total": len(out)}


TABLES = ["lb_snapshot", "lb_row", "quota_snapshot", "events", "submit_keys"]


def export(ctx: Context, fmt: str, out_dir: str) -> dict:
    if fmt not in ("csv", "json"):
        raise UsageError("--format must be csv or json.", "Example: ck export --format csv")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    data = {t: [dict(r) for r in ctx.store.db.execute(f"SELECT * FROM {t}")] for t in TABLES}
    files = []
    if fmt == "json":
        p = out / "ck-export.json"
        p.write_text(json.dumps({"schema": "ck/1", **data}, indent=2), encoding="utf-8")
        files.append(str(p))
    else:
        for t, rows in data.items():
            p = out / f"{t}.csv"
            with open(p, "w", newline="", encoding="utf-8") as f:
                cols = list(rows[0].keys()) if rows else [c[1] for c in ctx.store.db.execute(f"PRAGMA table_info({t})")]
                w = csv.DictWriter(f, fieldnames=cols)
                w.writeheader()
                w.writerows(rows)
            files.append(str(p))
    return {"format": fmt, "files": files, "rows": {t: len(r) for t, r in data.items()}}
