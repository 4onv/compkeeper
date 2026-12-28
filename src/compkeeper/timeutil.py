# Copyright 2026 James Liebel
# Licensed under the Apache License, Version 2.0. See LICENSE.
"""All times are stored in UTC. Display conversion lives here."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta


def utcnow() -> datetime:
    return datetime.now(UTC)


def iso(dt: datetime) -> str:
    """UTC ISO string with a trailing Z, seconds precision."""
    return as_utc(dt).strftime("%Y-%m-%dT%H:%M:%SZ")


def as_utc(dt: datetime) -> datetime:
    """Treat naive datetimes as UTC (the Kaggle SDK returns naive UTC)."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def parse_iso(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def utc_day(dt: datetime) -> str:
    return as_utc(dt).strftime("%Y-%m-%d")


def next_reset(dt: datetime) -> datetime:
    """The next 00:00 UTC, when the daily submission count resets."""
    d = as_utc(dt)
    return d.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)


def show(dt: datetime, tz_name: str = "UTC") -> str:
    """Format for people. Falls back to UTC if the zone name is unknown."""
    d = as_utc(dt)
    label = "UTC"
    if tz_name and tz_name.lower() == "local":  # the computer's own zone
        local = d.astimezone()
        return local.strftime("%Y-%m-%d %H:%M ") + (local.tzname() or "local")
    if tz_name and tz_name.upper() != "UTC":
        try:
            from zoneinfo import ZoneInfo

            d = d.astimezone(ZoneInfo(tz_name))
            label = tz_name
        except Exception:
            label = "UTC"
    return d.strftime("%Y-%m-%d %H:%M ") + label


def in_zone(dt: datetime, tz_name: str = "UTC") -> datetime:
    """The same moment in a display zone ("local" = the computer's own). Unknown names fall back to UTC."""
    d = as_utc(dt)
    if tz_name and tz_name.lower() == "local":
        return d.astimezone()
    if tz_name and tz_name.upper() != "UTC":
        try:
            from zoneinfo import ZoneInfo

            return d.astimezone(ZoneInfo(tz_name))
        except Exception:
            return d
    return d


def human_delta(seconds: float) -> str:
    seconds = max(0, int(seconds))
    h, rem = divmod(seconds, 3600)
    m = rem // 60
    return f"{h}h {m:02d}m"


def countdown(seconds: float) -> str:
    """'3d 04h' for long waits, '5h 07m' for short ones."""
    seconds = max(0, int(seconds))
    if seconds >= 2 * 86400:
        d, rem = divmod(seconds, 86400)
        return f"{d}d {rem // 3600:02d}h"
    return human_delta(seconds)
