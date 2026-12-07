"""Limits, argument parsing and number formatting shared by the Ask Reqly tools."""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

RAW_RETENTION = timedelta(days=14)
AGGREGATE_RETENTION = timedelta(days=90)
DEFAULT_RANGE = timedelta(hours=24)
MAX_SERIES_POINTS = 72
MAX_GROUPS = 25

BREAKDOWN_DIMENSIONS = ("host", "environment", "release", "status_code", "error_type", "method", "consumer_id")
GROUP_BY = ("none", "route", "hour", "day")


class ToolError(Exception):
    """Bad arguments; the message goes back to the model so it can retry."""


def parse_time(value, name: str) -> datetime | None:
    if value in (None, ""):
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        raise ToolError(f"{name} must be an ISO 8601 timestamp, got {value!r}")
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def time_range(args: dict, now: datetime, retention: timedelta, prefix: str = "") -> tuple[datetime, datetime]:
    """(start, end) from the arguments, defaulting to the last 24h and
    clamped to what the data source still holds."""
    end = parse_time(args.get(f"{prefix}end"), f"{prefix}end") or now
    try:
        start = parse_time(args.get(f"{prefix}start"), f"{prefix}start") or end - DEFAULT_RANGE
    except OverflowError:  # an end within a day of year 1
        raise ToolError(f"{prefix}end is before any data (data goes back {retention.days} days from now)")
    end = min(end, now)
    start = max(start, now - retention)
    if start >= end:
        raise ToolError(
            f"empty time range {start.isoformat()} .. {end.isoformat()} "
            f"(data goes back {retention.days} days from now)"
        )
    return start, end


def num(value, digits: int = 4):
    """Rounded for the model: fewer tokens, and no false precision."""
    if value is None:
        return None
    value = float(value)
    if math.isnan(value):
        return None
    if value == int(value) and abs(value) < 1e15:
        return int(value)
    return float(f"{value:.{digits}g}")


def ts(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


def stats_row(row) -> dict:
    requests = int(row["requests"] or 0)
    errors = int(row["errors"] or 0)
    return {
        "requests": requests,
        "errors": errors,
        "error_rate": num(errors / requests) if requests else None,
        "p50_ms": num(row["p50_ms"]),
        "p95_ms": num(row["p95_ms"]),
        "p99_ms": num(row["p99_ms"]),
    }


def retention_for(sketches: bool) -> timedelta:
    return AGGREGATE_RETENTION if sketches else RAW_RETENTION
