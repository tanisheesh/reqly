"""Time series for the charts: latency percentiles, error rate, status codes."""

from __future__ import annotations

import asyncpg

from .catalog import WINDOW_TO_BUCKET, interval_for_window, sketches_or_no_environment


async def get_latency_series(
    pool: asyncpg.Pool, service_name: str, route: str | None, window: str, environment: str | None = None
) -> list[dict]:
    interval = interval_for_window(window)
    if await sketches_or_no_environment(pool, environment):
        # Real percentiles at any level: sketches roll up across routes (and
        # methods/environments) and across time into one distribution.
        rows = await pool.fetch(
            f"""
            SELECT time_bucket('{WINDOW_TO_BUCKET[window]}', bucket) AS bucket,
                   sum(request_count) AS request_count,
                   approx_percentile(0.50, rollup(latency)) AS p50_ms,
                   approx_percentile(0.95, rollup(latency)) AS p95_ms,
                   approx_percentile(0.99, rollup(latency)) AS p99_ms
            FROM api_latency_1min
            WHERE service_name = $1 AND ($2::text IS NULL OR route = $2)
              AND ($3::text IS NULL OR environment = $3)
              AND bucket > now() - interval '{interval}'
            GROUP BY 1 ORDER BY 1
            """,
            service_name,
            route,
            environment,
        )
        return [dict(r) for r in rows]

    if route:
        # Single route: one row per (bucket, route) so avg == the value itself.
        rows = await pool.fetch(
            f"""
            SELECT bucket, sum(request_count) AS request_count,
                   avg(p50_ms) AS p50_ms, avg(p95_ms) AS p95_ms, avg(p99_ms) AS p99_ms
            FROM route_latency_1min
            WHERE service_name = $1 AND route = $2 AND bucket > now() - interval '{interval}'
            GROUP BY bucket ORDER BY bucket
            """,
            service_name,
            route,
        )
    else:
        # Service-level: multiple routes per bucket. You cannot average percentiles —
        # avg(p95) across routes is statistically meaningless. Use max() as a
        # conservative upper bound: the true service p95 is <= max(route p95s).
        rows = await pool.fetch(
            f"""
            SELECT bucket, sum(request_count) AS request_count,
                   max(p50_ms) AS p50_ms, max(p95_ms) AS p95_ms, max(p99_ms) AS p99_ms
            FROM route_latency_1min
            WHERE service_name = $1 AND bucket > now() - interval '{interval}'
            GROUP BY bucket ORDER BY bucket
            """,
            service_name,
        )
    return [dict(r) for r in rows]


async def get_error_rate_series(
    pool: asyncpg.Pool, service_name: str, route: str | None, window: str, environment: str | None = None
) -> list[dict]:
    if await sketches_or_no_environment(pool, environment):
        # The 1-minute aggregate is current to the last minute, so every
        # window gets fresh error rates (the hourly view lags by up to 2h).
        interval = interval_for_window(window)
        rows = await pool.fetch(
            f"""
            SELECT time_bucket('{WINDOW_TO_BUCKET[window]}', bucket) AS bucket,
                   sum(request_count) AS request_count,
                   sum(error_count) AS error_count,
                   sum(error_count)::float / nullif(sum(request_count), 0) AS error_rate
            FROM api_latency_1min
            WHERE service_name = $1 AND ($2::text IS NULL OR route = $2)
              AND ($3::text IS NULL OR environment = $3)
              AND bucket > now() - interval '{interval}'
            GROUP BY 1 ORDER BY 1
            """,
            service_name,
            route,
            environment,
        )
        return [dict(r) for r in rows]

    # route_errors_1hour has end_offset=1h so the last full hour is always a gap.
    # For the 1h window that gap covers the entire range — fall back to raw events
    # with 5-minute resolution so the chart isn't empty.
    if window == "1h":
        if route:
            rows = await pool.fetch(
                """
                SELECT
                    time_bucket('5 minutes', time) AS bucket,
                    count(*) AS request_count,
                    count(*) FILTER (WHERE is_error) AS error_count,
                    CASE WHEN count(*) > 0
                         THEN (count(*) FILTER (WHERE is_error))::float / count(*)
                         ELSE 0 END AS error_rate
                FROM request_events
                WHERE service_name = $1 AND route = $2 AND time > now() - INTERVAL '1 hour'
                GROUP BY bucket ORDER BY bucket
                """,
                service_name,
                route,
            )
        else:
            rows = await pool.fetch(
                """
                SELECT
                    time_bucket('5 minutes', time) AS bucket,
                    count(*) AS request_count,
                    count(*) FILTER (WHERE is_error) AS error_count,
                    CASE WHEN count(*) > 0
                         THEN (count(*) FILTER (WHERE is_error))::float / count(*)
                         ELSE 0 END AS error_rate
                FROM request_events
                WHERE service_name = $1 AND time > now() - INTERVAL '1 hour'
                GROUP BY bucket ORDER BY bucket
                """,
                service_name,
            )
        return [dict(r) for r in rows]

    interval = interval_for_window(window)
    if route:
        rows = await pool.fetch(
            f"""
            SELECT bucket, sum(request_count) AS request_count,
                   sum(error_count) AS error_count,
                   CASE WHEN sum(request_count) > 0
                        THEN sum(error_count)::float / sum(request_count)
                        ELSE 0 END AS error_rate
            FROM route_errors_1hour
            WHERE service_name = $1 AND route = $2 AND bucket > now() - interval '{interval}'
            GROUP BY bucket ORDER BY bucket
            """,
            service_name,
            route,
        )
    else:
        rows = await pool.fetch(
            f"""
            SELECT bucket, sum(request_count) AS request_count,
                   sum(error_count) AS error_count,
                   CASE WHEN sum(request_count) > 0
                        THEN sum(error_count)::float / sum(request_count)
                        ELSE 0 END AS error_rate
            FROM route_errors_1hour
            WHERE service_name = $1 AND bucket > now() - interval '{interval}'
            GROUP BY bucket ORDER BY bucket
            """,
            service_name,
        )
    return [dict(r) for r in rows]


async def get_status_distribution(
    pool: asyncpg.Pool, service_name: str, route: str | None, window: str, environment: str | None = None
) -> list[dict]:
    if environment:
        # The hourly status view has no environment; raw events (kept 14 days)
        # do, and the dashboard's windows are at most 7 days.
        await sketches_or_no_environment(pool, environment)
        interval = interval_for_window(window)
        rows = await pool.fetch(
            f"""
            SELECT status_code, count(*) AS count
            FROM request_events
            WHERE service_name = $1 AND ($2::text IS NULL OR route = $2) AND environment = $3
              AND time > now() - interval '{interval}'
            GROUP BY status_code ORDER BY status_code
            """,
            service_name,
            route,
            environment,
        )
        return [dict(r) for r in rows]
    # Same end_offset gap as error rate — use raw events for the 1h window.
    if window == "1h":
        if route:
            rows = await pool.fetch(
                """
                SELECT status_code, count(*) AS count
                FROM request_events
                WHERE service_name = $1 AND route = $2 AND time > now() - INTERVAL '1 hour'
                GROUP BY status_code ORDER BY status_code
                """,
                service_name,
                route,
            )
        else:
            rows = await pool.fetch(
                """
                SELECT status_code, count(*) AS count
                FROM request_events
                WHERE service_name = $1 AND time > now() - INTERVAL '1 hour'
                GROUP BY status_code ORDER BY status_code
                """,
                service_name,
            )
        return [dict(r) for r in rows]

    interval = interval_for_window(window)
    if route:
        rows = await pool.fetch(
            f"""
            SELECT status_code, sum(count) AS count
            FROM route_status_distribution_1hour
            WHERE service_name = $1 AND route = $2 AND bucket > now() - interval '{interval}'
            GROUP BY status_code ORDER BY status_code
            """,
            service_name,
            route,
        )
    else:
        rows = await pool.fetch(
            f"""
            SELECT status_code, sum(count) AS count
            FROM route_status_distribution_1hour
            WHERE service_name = $1 AND bucket > now() - interval '{interval}'
            GROUP BY status_code ORDER BY status_code
            """,
            service_name,
        )
    return [dict(r) for r in rows]
