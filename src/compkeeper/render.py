# Copyright 2026 James Liebel
# Licensed under the Apache License, Version 2.0. See LICENSE.
"""Plain-text output for people. One small function per command."""

from __future__ import annotations

from .timeutil import human_delta, parse_iso, show


def _score(x) -> str:
    return "-" if x is None else f"{x:.5f}".rstrip("0").rstrip(".")


def status(d: dict, tz: str) -> str:
    lines = [
        f"Competition: {d['competition']}",
        f"Submissions today: {d['used_today']} of {d['daily_limit']} used (reserve {d['reserve']})",
        f"Slots ck can use now: {d['slots_usable_now']}",
        f"Daily count resets at 00:00 UTC ({show(parse_iso(d['reset_utc']), tz)}), "
        f"in {human_delta(d['seconds_to_reset'])}",
        f"Scores still pending: {d['pending_scores']}",
    ]
    q = d["quota"]
    if q:
        lines.append(
            f"GPU quota left: {q['gpu_left_hours']}h of {q['gpu_total_hours']}h"
            f"   TPU: {q['tpu_left_hours']}h of {q['tpu_total_hours']}h"
            + (f"   (refreshes {show(parse_iso(q['refresh_utc']), tz)})" if q["refresh_utc"] else "")
        )
    else:
        lines.append("GPU/TPU quota: not available")
    if d["last_lb_snapshot_utc"]:
        lines.append(f"Last leaderboard snapshot: {human_delta(d['last_lb_snapshot_age_seconds'])} ago")
    else:
        lines.append("Last leaderboard snapshot: none yet. Run: ck lb snap")
    if not d["allow_submit"]:
        lines.append("Submitting is OFF (allow_submit = false in ck.toml): read-only mode.")
    return "\n".join(lines)


def subs(d: dict, tz: str) -> str:
    if not d["submissions"]:
        return "No submissions yet."
    lines = [f"{'time (' + tz + ')':<22}{'status':<10}{'public':<10}{'private':<10}message"]
    for s in d["submissions"]:
        lines.append(
            f"{show(parse_iso(s['date_utc']), tz):<22}{s['status']:<10}{_score(s['public_score']):<10}"
            f"{_score(s['private_score']):<10}{s['description']}"
        )
    lines.append(f"({len(d['submissions'])} of {d['total']} shown)")
    if d["synced"]:
        lines.append(f"Recorded {d['new_events']} new scored submission(s).")
        for r in d["reconciled"]:
            lines.append(f"Earlier interrupted submit '{r['message']}': {r['result']}")
    return "\n".join(lines)


def lb_snap(d: dict, tz: str) -> str:
    if not d["new_snapshot"]:
        return "A snapshot for this minute already exists; nothing new saved."
    out = f"Saved leaderboard snapshot ({d['rows_saved']} rows). Top score {_score(d['top_score'])}."
    if d["your_rank"]:
        out += f" You: rank {d['your_rank']}, score {_score(d['your_score'])}."
    if d["note"]:
        out += "\n" + d["note"]
    return out


def lb_history(d: dict, tz: str) -> str:
    if not d["snapshots"]:
        return "No snapshots yet. Run: ck lb snap   (run it daily; Kaggle keeps no leaderboard history)"
    n = d["top_n"]
    lines = [f"{'time (' + tz + ')':<22}{'rank':<6}{'you':<10}{'top 1':<10}{'gap':<10}{'top ' + str(n):<10}gap"]
    for s in d["snapshots"]:
        lines.append(
            f"{show(parse_iso(s['taken_utc']), tz):<22}{s['your_rank'] or '-':<6}{_score(s['your_score']):<10}"
            f"{_score(s['top1_score']):<10}{_score(s['gap_to_top1']):<10}{_score(s['topn_score']):<10}"
            f"{_score(s['gap_to_topn'])}"
        )
    lines.append(d["gap_note"])
    return "\n".join(lines)


def check(d: dict, tz: str) -> str:
    if d["ok"]:
        return f"OK: {d['file']} looks like a valid submission." + "".join(f"\n  Note: {n}" for n in d["notes"])
    return f"PROBLEM with {d['file']}:" + "".join(f"\n  - {p}" for p in d["problems"]) + f"\n  Fix: {d['fix']}"


def submit(d: dict, tz: str) -> str:
    head = (
        f"{d['target']}  ->  {d['competition']}\n  message: {d['message']}\n"
        f"  slots today: {d['used_today']} of {d['daily_limit']} used, reserve {d['reserve']}, "
        f"{d['slots_left_after']} left after this one"
    )
    for n in d["check"]["notes"]:
        head += f"\n  note: {n}"
    r = d["result"]
    if r == "dry_run":
        blocked = d.get("blocked")
        extra = (
            f"\n  BLOCKED: {blocked['message']}" + (f"\n  Fix: {blocked['fix']}" if blocked.get("fix") else "")
            if blocked
            else ""
        )
        return head + "\nDRY RUN: nothing was sent." + extra + f"\n{d['next']}"
    if r == "sent":
        return head + f"\nSENT (ref {d['ref']}). Check the score later with: ck subs --sync"
    return head + f"\nSKIPPED: already sent earlier ({d['reason']}). Nothing new was sent."


def fill(d: dict, tz: str) -> str:
    mode = "DRY RUN (nothing is sent without --yes)" if d["dry_run"] else "LIVE"
    lines = [
        f"ck fill: {mode}. Slots usable now: {d['slots_usable_now']} "
        f"({d['used_today']} of {d['daily_limit']} used, reserve {d['reserve']})"
    ]
    for e in d["entries"]:
        what = {
            "send": "would send" if d["dry_run"] else (e.get("result") or "send"),
            "skip": "skip",
            "failed": "FAILED",
        }[e["action"]]
        reason = f"  ({e['reason']})" if e.get("reason") else ""
        lines.append(f"  line {e['line']:<3}{what:<11}{e['target']} | {e['message']}{reason}")
    if not d["entries"]:
        lines.append("  The queue is empty. Add lines like: preds/day1.csv | day 1 baseline")
    lines.append(f"Sent {d['sent']}." if not d["dry_run"] else f"{d['planned']} would be sent. Run: ck fill --yes")
    if d["error"]:
        lines.append(f"Stopped: {d['error']['message']}\n  Fix: {d['error']['fix']}")
    return "\n".join(lines)


def log(d: dict, tz: str) -> str:
    if not d["events"]:
        return "No submissions recorded by ck yet."
    lines = [f"{'time (' + tz + ')':<22}{'result':<9}{'by':<12}what"]
    for e in d["events"]:
        what = f"{e['target'] or ''} | {e['message']}" + (f"  [{e['detail']}]" if e["detail"] else "")
        lines.append(f"{show(parse_iso(e['time_utc']), tz):<22}{e['result']:<9}{(e['by'] or '-'):<12}{what}")
    return "\n".join(lines)


def export(d: dict, tz: str) -> str:
    return (
        "Wrote:\n"
        + "\n".join("  " + f for f in d["files"])
        + "\nRows: "
        + ", ".join(f"{k}={v}" for k, v in d["rows"].items())
    )
