"""Per-route and per-release tables, release markers and the live request rate."""

from __future__ import annotations

import asyncpg

from .catalog import interval_for_window, sketches_or_no_environment


async def get_top_routes(
    pool: asyncpg.Pool, service_name: str, window: str, environment: str | None = None
) -> list[dict]:
    interval = interval_for_window(window)
    if await sketches_or_no_environment(pool, environment):
        # Every window, 1h included: the 1-minute sketches are current to the
        # minute and carry error counts, so there's no raw-table scan.
        rows = await pool.fetch(
            f"""
            SELECT route,
                   sum(request_count) AS request_count,
                   approx_percentile(0.95, rollup(latency)) AS p95_ms,
                   coalesce(sum(error_count)::float / nullif(sum(request_count), 0), 0) AS error_rate
            FROM api_latency_1min
            WHERE service_name = $1 AND ($2::text IS NULL OR environment = $2)
              AND bucket > now() - interval '{interval}'
            GROUP BY route
            ORDER BY request_count DESC
            LIMIT 20
            """,
            service_name,
            environment,
        )
        return [dict(r) for r in rows]

    # Without sketches, the 1h window reads raw events: route_errors_1hour has
    # no data for it (end_offset=1h gap), so the LEFT JOIN would zero every
    # error rate. Raw events also give an exact per-route p95.
    if window == "1h":
        rows = await pool.fetch(
            """
            SELECT
                route,
                count(*) AS request_count,
                percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms) AS p95_ms,
                CASE WHEN count(*) > 0
                     THEN (count(*) FILTER (WHERE is_error))::float / count(*)
                     ELSE 0 END AS error_rate
            FROM request_events
            WHERE service_name = $1 AND time > now() - INTERVAL '1 hour'
            GROUP BY route
            ORDER BY request_count DESC
            LIMIT 20
            """,
            service_name,
        )
        return [dict(r) for r in rows]

    # For longer windows, use the pre-aggregated views for performance.
    # max(p95_ms) over time buckets per route: conservative upper bound, avoids
    # the invalid avg-of-percentiles pattern while staying in the right direction.
    # Each view is reduced to one row per route BEFORE joining -- joining the
    # 1-minute rows to hourly rows directly repeats every hourly error row once
    # per active minute, which skews the error rate toward busy hours.
    rows = await pool.fetch(
        f"""
        WITH latency AS (
            SELECT route,
                   sum(request_count) AS request_count,
                   max(p95_ms) AS p95_ms
            FROM route_latency_1min
            WHERE service_name = $1 AND bucket > now() - interval '{interval}'
            GROUP BY route
        ),
        errors AS (
            SELECT route,
                   sum(error_count)::float / nullif(sum(request_count), 0) AS error_rate
            FROM route_errors_1hour
            WHERE service_name = $1 AND bucket > now() - interval '{interval}'
            GROUP BY route
        )
        SELECT l.route, l.request_count, l.p95_ms, coalesce(e.error_rate, 0) AS error_rate
        FROM latency l
        LEFT JOIN errors e USING (route)
        ORDER BY l.request_count DESC
        LIMIT 20
        """,
        service_name,
    )
    return [dict(r) for r in rows]


RELEASE_STATS_DAYS = 14  # raw-event retention: per-release stats can't look further back


async def list_releases(pool: asyncpg.Pool, service_name: str, limit: int = 20) -> list[dict]:
    """Most recent releases of a service, newest first, with request volume,
    error rate and p95 over the raw-retention window. Releases older than
    that window still appear (from the deployments table) with zero stats."""
    deployments = await pool.fetch(
        """
        SELECT release,
               min(first_seen_at) AS first_seen_at,
               max(last_seen_at) AS last_seen_at,
               array_remove(array_agg(DISTINCT nullif(environment, '')), NULL) AS environments
        FROM deployments
        WHERE service_name = $1
        GROUP BY release
        ORDER BY first_seen_at DESC
        LIMIT $2
        """,
        service_name,
        limit,
    )
    if not deployments:
        return []
    stats = await pool.fetch(
        f"""
        SELECT release,
               count(*) AS request_count,
               avg(is_error::int)::float AS error_rate,
               percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms) AS p95_ms
        FROM request_events
        WHERE service_name = $1 AND release = ANY($2::text[])
          AND time > now() - interval '{RELEASE_STATS_DAYS} days'
        GROUP BY release
        """,
        service_name,
        [d["release"] for d in deployments],
    )
    by_release = {s["release"]: s for s in stats}
    releases = []
    for d in deployments:
        s = by_release.get(d["release"])
        releases.append({
            "release": d["release"],
            "first_seen_at": d["first_seen_at"],
            "last_seen_at": d["last_seen_at"],
            "environments": list(d["environments"] or []),
            "request_count": s["request_count"] if s else 0,
            "error_rate": s["error_rate"] if s else None,
            "p95_ms": s["p95_ms"] if s else None,
        })
    return releases


async def get_release_markers(
    pool: asyncpg.Pool, service_name: str, window: str, environment: str | None = None
) -> list[dict]:
    """Releases first seen inside the window -- drawn as deploy markers on
    the dashboard's time-series charts."""
    interval = interval_for_window(window)
    rows = await pool.fetch(
        f"""
        SELECT release, min(first_seen_at) AS first_seen_at
        FROM deployments
        WHERE service_name = $1 AND ($2::text IS NULL OR environment = $2)
        GROUP BY release
        HAVING min(first_seen_at) > now() - interval '{interval}'
        ORDER BY first_seen_at
        """,
        service_name,
        environment,
    )
    return [dict(r) for r in rows]


async def get_request_rate(pool: asyncpg.Pool, service_name: str, environment: str | None = None) -> dict:
    """Polls the raw events table directly (not the 1-minute aggregate) for
    the last 60 seconds, so this one tile feels more 'live' in a demo without
    needing a push transport for the whole dashboard.
    """
    row = await pool.fetchrow(
        """
        SELECT count(*) AS request_count
        FROM request_events
        WHERE service_name = $1 AND ($2::text IS NULL OR environment = $2)
          AND time > now() - interval '60 seconds'
        """,
        service_name,
        environment,
    )
    return {"requests_per_minute": row["request_count"] if row else 0}
