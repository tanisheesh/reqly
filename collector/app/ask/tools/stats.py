"""Request stats: one period, two periods compared, and breakdowns by a dimension."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from ...db import queries
from .common import (
    BREAKDOWN_DIMENSIONS,
    GROUP_BY,
    MAX_GROUPS,
    MAX_SERIES_POINTS,
    RAW_RETENTION,
    ToolError,
    num,
    retention_for,
    stats_row,
    time_range,
    ts,
)


async def _stats(pool, service, start, end, route, environment, group_by) -> list[dict]:
    group_expr = {
        "none": None,
        "route": "route",
        "hour": "time_bucket('1 hour', {t})",
        "day": "time_bucket('1 day', {t})",
    }[group_by]

    if await queries.sketches_available(pool):
        source, t = "api_latency_1min", "bucket"
        measures = """sum(request_count) AS requests, sum(error_count) AS errors,
               approx_percentile(0.50, rollup(latency)) AS p50_ms,
               approx_percentile(0.95, rollup(latency)) AS p95_ms,
               approx_percentile(0.99, rollup(latency)) AS p99_ms"""
    else:
        source, t = "request_events", "time"
        measures = """count(*) AS requests, count(*) FILTER (WHERE is_error) AS errors,
               percentile_cont(0.50) WITHIN GROUP (ORDER BY duration_ms) AS p50_ms,
               percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms) AS p95_ms,
               percentile_cont(0.99) WITHIN GROUP (ORDER BY duration_ms) AS p99_ms"""

    key = group_expr.format(t=t) if group_expr else "NULL"
    order = "requests DESC" if group_by == "route" else "1"
    rows = await pool.fetch(
        f"""
        SELECT {key} AS key, {measures}
        FROM {source}
        WHERE service_name = $1 AND {t} >= $2 AND {t} < $3
          AND ($4::text IS NULL OR route = $4)
          AND ($5::text IS NULL OR environment = $5)
        GROUP BY 1
        ORDER BY {order}
        LIMIT {MAX_GROUPS if group_by == "route" else MAX_SERIES_POINTS}
        """,
        service, start, end, route, environment,
    )
    out = []
    for r in rows:
        if not r["requests"]:
            continue
        item = stats_row(r)
        if group_by == "route":
            item = {"route": r["key"], **item}
        elif group_by in ("hour", "day"):
            item = {group_by: ts(r["key"]), **item}
        out.append(item)
    return out


async def get_stats(pool, service: str, args: dict, now: datetime) -> dict:
    group_by = args.get("group_by") or "none"
    if group_by not in GROUP_BY:
        raise ToolError(f"group_by must be one of {', '.join(GROUP_BY)}")
    start, end = time_range(args, now, retention_for(await queries.sketches_available(pool)))
    if group_by == "hour" and end - start > timedelta(hours=MAX_SERIES_POINTS):
        raise ToolError(f"group_by=hour covers at most {MAX_SERIES_POINTS}h; narrow the range or use day")
    rows = await _stats(
        pool, service, start, end, args.get("route") or None, args.get("environment") or None, group_by
    )
    result = {"range": [ts(start), ts(end)], "route": args.get("route") or "all routes"}
    if group_by == "none":
        result["stats"] = rows[0] if rows else {"requests": 0}
    else:
        result["rows"] = rows
    return result


def _change(before: dict, after: dict) -> dict:
    change = {}
    for metric in ("error_rate", "p50_ms", "p95_ms", "p99_ms"):
        b, a = before.get(metric), after.get(metric)
        if b is not None and a is not None:
            change[metric] = {"delta": num(a - b), "ratio": num(a / b) if b else None}
    return change


MAX_CHANGED_ROUTES = 8


async def compare_periods(pool, service: str, args: dict, now: datetime) -> dict:
    retention = retention_for(await queries.sketches_available(pool))
    route, environment = args.get("route") or None, args.get("environment") or None
    by_route = bool(args.get("by_route")) and route is None
    ranges = {
        label: time_range(args, now, retention, prefix=f"{label}_") for label in ("before", "after")
    }
    out: dict[str, Any] = {"route": route or "all routes"}
    for label, (start, end) in ranges.items():
        rows = await _stats(pool, service, start, end, route, environment, "none")
        out[label] = {"range": [ts(start), ts(end)], **(rows[0] if rows else {"requests": 0})}
    out["change"] = _change(out["before"], out["after"])
    if not by_route:
        return out

    # Per route, the routes that changed most first: by error-rate increase,
    # then by p95 ratio.
    per_period = {
        label: {r["route"]: r for r in await _stats(pool, service, start, end, None, environment, "route")}
        for label, (start, end) in ranges.items()
    }
    routes = []
    for name, after in per_period["after"].items():
        before = per_period["before"].get(name)
        if before is None:
            routes.append({"route": name, "new_in_after": True, "after": after})
            continue
        change = _change(before, after)
        routes.append({"route": name, "before": before, "after": after, "change": change})

    def severity(item):
        change = item.get("change", {})
        return (
            (change.get("error_rate") or {}).get("delta") or 0,
            (change.get("p95_ms") or {}).get("ratio") or 0,
        )

    routes.sort(key=severity, reverse=True)
    out["routes_most_changed"] = routes[:MAX_CHANGED_ROUTES]
    return out


async def get_breakdown(pool, service: str, args: dict, now: datetime) -> dict:
    dimension = args.get("dimension")
    if dimension not in BREAKDOWN_DIMENSIONS:
        raise ToolError(f"dimension must be one of {', '.join(BREAKDOWN_DIMENSIONS)}")
    start, end = time_range(args, now, RAW_RETENTION)
    rows = await pool.fetch(
        f"""
        SELECT coalesce({dimension}::text, '(none)') AS value,
               count(*) AS requests,
               count(*) FILTER (WHERE is_error) AS errors,
               percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms) AS p95_ms
        FROM request_events
        WHERE service_name = $1 AND time >= $2 AND time < $3
          AND ($4::text IS NULL OR route = $4)
          AND ($5::text IS NULL OR environment = $5)
        GROUP BY 1
        ORDER BY requests DESC
        LIMIT {MAX_GROUPS}
        """,
        service, start, end, args.get("route") or None, args.get("environment") or None,
    )
    total = sum(r["requests"] for r in rows)
    total_errors = sum(r["errors"] for r in rows)
    values = [
        {
            "value": r["value"],
            "requests": r["requests"],
            "share_of_requests": num(r["requests"] / total) if total else None,
            "errors": r["errors"],
            "share_of_errors": num(r["errors"] / total_errors) if total_errors else None,
            "error_rate": num(r["errors"] / r["requests"]),
            "p95_ms": num(r["p95_ms"]),
        }
        for r in rows
    ]
    return {
        "range": [ts(start), ts(end)],
        "route": args.get("route") or "all routes",
        "dimension": dimension,
        "values": values,
    }
