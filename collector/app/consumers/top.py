"""Where the top consumers of a window are read from.

- consumer_totals_1hour (TimescaleDB Toolkit, migration 016): one row per
  hour and consumer with a latency sketch, so any window is ~170 rows a
  week per consumer and the p95 comes from the sketch.
- Without the Toolkit: the raw events up to 7 days (exact p95), the
  per-route hourly rollup beyond (no p95).

Each returns (totals row, top rows) with the same columns.
"""

from __future__ import annotations

from datetime import datetime

import asyncpg

from ..db.hourly import first_full_hour

TOP_CONSUMERS = 50


# consumer_totals_1hour's whole hours from $3 = first_full_hour($2), and the
# partial hour before them from the raw rows (with a sketch of the same
# parameters, so the two roll up together).
_TOTALS = """
    SELECT consumer_id, request_count, error_count, last_seen, latency
    FROM consumer_totals_1hour WHERE service_name = $1 AND bucket >= $3
    UNION ALL
    SELECT consumer_id, count(*), count(*) FILTER (WHERE is_error), max(time), uddsketch(1000, 0.005, duration_ms)
    FROM request_events WHERE service_name = $1 AND time >= $2 AND time < $3
    GROUP BY consumer_id
"""
# The same split for consumer_usage_1hour: one row per consumer and route.
_USAGE = """
    SELECT consumer_id, route, request_count, error_count, bucket + interval '1 hour' AS seen
    FROM consumer_usage_1hour WHERE service_name = $1 AND bucket >= $3
    UNION ALL
    SELECT consumer_id, route, count(*), count(*) FILTER (WHERE is_error), max(time)
    FROM request_events WHERE service_name = $1 AND time >= $2 AND time < $3
    GROUP BY consumer_id, route
"""


async def from_totals(pool: asyncpg.Pool, service: str, start: datetime) -> tuple:
    hour = first_full_hour(start)
    totals = await pool.fetchrow(
        f"""
        SELECT coalesce(sum(request_count), 0) AS requests,
               coalesce(sum(request_count) FILTER (WHERE consumer_id IS NOT NULL), 0) AS with_consumer,
               count(DISTINCT consumer_id) AS consumers
        FROM ({_TOTALS}) t
        """,
        service, start, hour,
    )
    top = await pool.fetch(
        f"""
        SELECT consumer_id, sum(request_count) AS requests, sum(error_count) AS errors, max(last_seen) AS last_seen
        FROM ({_TOTALS}) t WHERE consumer_id IS NOT NULL
        GROUP BY consumer_id ORDER BY requests DESC LIMIT {TOP_CONSUMERS}
        """,
        service, start, hour,
    )
    ids = [r["consumer_id"] for r in top]
    # p95 and route counts only for the consumers listed, not all of them.
    p95 = dict(await pool.fetch(
        f"""
        SELECT consumer_id, approx_percentile(0.95, rollup(latency))
        FROM ({_TOTALS}) t WHERE consumer_id = ANY($4::text[])
        GROUP BY consumer_id
        """,
        service, start, hour, ids,
    ))
    routes = dict(await pool.fetch(
        f"""
        SELECT consumer_id, count(DISTINCT route)
        FROM ({_USAGE}) u WHERE consumer_id = ANY($4::text[])
        GROUP BY consumer_id
        """,
        service, start, hour, ids,
    ))
    rows = [{**r, "routes": routes.get(r["consumer_id"], 0), "p95_ms": p95.get(r["consumer_id"])} for r in top]
    return totals, rows


async def from_raw(pool: asyncpg.Pool, service: str, start: datetime) -> tuple:
    totals = await pool.fetchrow(
        """
        SELECT count(*) AS requests, count(consumer_id) AS with_consumer,
               count(DISTINCT consumer_id) AS consumers
        FROM request_events WHERE service_name = $1 AND time > $2
        """,
        service, start,
    )
    rows = await pool.fetch(
        f"""
        SELECT consumer_id, count(*) AS requests, count(*) FILTER (WHERE is_error) AS errors,
               count(DISTINCT route) AS routes, max(time) AS last_seen,
               percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms) AS p95_ms
        FROM request_events
        WHERE service_name = $1 AND time > $2 AND consumer_id IS NOT NULL
        GROUP BY consumer_id ORDER BY requests DESC LIMIT {TOP_CONSUMERS}
        """,
        service, start,
    )
    return totals, rows


async def from_usage(pool: asyncpg.Pool, service: str, start: datetime) -> tuple:
    hour = first_full_hour(start)
    totals = await pool.fetchrow(
        f"""
        SELECT coalesce(sum(request_count), 0) AS requests,
               coalesce(sum(request_count) FILTER (WHERE consumer_id IS NOT NULL), 0) AS with_consumer,
               count(DISTINCT consumer_id) AS consumers
        FROM ({_USAGE}) u
        """,
        service, start, hour,
    )
    rows = await pool.fetch(
        f"""
        SELECT consumer_id, sum(request_count) AS requests, sum(error_count) AS errors,
               count(DISTINCT route) AS routes, max(seen) AS last_seen, NULL::float AS p95_ms
        FROM ({_USAGE}) u WHERE consumer_id IS NOT NULL
        GROUP BY consumer_id ORDER BY requests DESC LIMIT {TOP_CONSUMERS}
        """,
        service, start, hour,
    )
    return totals, rows
