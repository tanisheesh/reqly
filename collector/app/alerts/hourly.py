"""Hourly anomaly check -> alerts.

Every hour (at :15) the last completed hour of each service is compared with
the same weekday-hour in the previous 8 weeks, using the same statistics as
the weekly report. Each anomalous route opens an alert (or updates its open
one); an open alert resolves after RESOLVE_AFTER without a detection.
Notifications go out on open, every RENOTIFY_AFTER while it keeps firing,
and on resolve.

Two collectors on one database don't both run it: the scheduler claims each
hour in scheduled_runs first (insights/scheduler.py). The unique open-alert
index and the FOR UPDATE below would also keep a second run from opening or
re-notifying an alert twice.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

import asyncpg

from ..consumers.queries import add_affected_consumers
from ..insights.anomaly_detection import detect_anomalies
from ..insights.deploys import add_release_context
from ..insights.hints import add_hints
from ..logs import log_safe
from ..traces import add_trace_ids
from . import actions, client_errors, llm_cost, notifier
from .detections import BASELINE_WEEKS, RESOLVE_AFTER, apply_detections

__all__ = ["BASELINE_WEEKS", "RESOLVE_AFTER", "apply_detections", "check_service", "run_hourly_check"]

logger = logging.getLogger("reqly.collector")

_HOURLY_ROWS_SQL = """
SELECT bucket, route, request_count, error_count, error_rate, p95_ms
FROM route_errors_1hour
WHERE service_name = $1 AND bucket = ANY($2::timestamptz[])
"""


def last_complete_hour(now: datetime) -> datetime:
    return now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=1)


async def _hour_rows(pool: asyncpg.Pool, service_name: str, hour: datetime) -> list[dict]:
    slots = [hour - timedelta(weeks=k) for k in range(BASELINE_WEEKS + 1)]
    rows = await pool.fetch(_HOURLY_ROWS_SQL, service_name, slots)
    return [dict(r) for r in rows]


async def _refresh_hour(pool: asyncpg.Pool, hour: datetime) -> None:
    # route_errors_1hour's policy stops an hour short of now (end_offset), so
    # the hour being checked isn't materialized yet; refresh it explicitly.
    async with pool.acquire() as conn:
        await conn.execute(
            "CALL refresh_continuous_aggregate('route_errors_1hour', $1::timestamptz, $2::timestamptz)",
            hour,
            hour + timedelta(hours=1),
        )


async def check_service(
    pool: asyncpg.Pool,
    service_name: str,
    hour: datetime,
    now: datetime,
    channels: notifier.Channels,
    renotify_after: timedelta,
) -> list[tuple[str, dict]]:
    rows = await _hour_rows(pool, service_name, hour)
    anomalies = [
        a.to_dict()
        for a in detect_anomalies(rows, now=hour + timedelta(hours=1), recent_window=timedelta(hours=1))
    ]
    for enrich in (add_release_context, add_hints, add_affected_consumers, add_trace_ids):
        try:
            await enrich(pool, service_name, anomalies)
        except Exception:
            logger.exception("alert enrichment %s failed for service=%s", enrich.__name__, log_safe(service_name))

    events = await apply_detections(pool, service_name, hour, anomalies, now, renotify_after)
    for event, alert in events:
        await actions.deliver(pool, channels, event, alert, now)
    return events


async def run_hourly_check(
    pool: asyncpg.Pool,
    services: list[str],
    channels: notifier.Channels,
    renotify_after: timedelta,
    now: datetime | None = None,
    llm_cost_min_usd: float | None = None,
    client_error_statuses: tuple[int, ...] = (),
) -> int:
    """Error/latency anomalies for every service, then client-error (4xx)
    spikes for `client_error_statuses`, then (when llm_cost_min_usd is set)
    LLM cost anomalies."""
    now = now or datetime.now(timezone.utc)
    hour = last_complete_hour(now)
    await _refresh_hour(pool, hour)
    if client_error_statuses:
        await client_errors.refresh_hour(pool, hour)
    if llm_cost_min_usd is not None:
        await llm_cost.refresh_hour(pool, hour)
    total = 0
    for service_name in services:
        try:
            total += len(await check_service(pool, service_name, hour, now, channels, renotify_after))
        except Exception:
            logger.exception("hourly alert check failed for service=%s", log_safe(service_name))
        if client_error_statuses:
            try:
                total += len(await client_errors.check_service(
                    pool, service_name, hour, now, channels, renotify_after, client_error_statuses
                ))
            except Exception:
                logger.exception("client error check failed for service=%s", log_safe(service_name))
        if llm_cost_min_usd is None:
            continue
        try:
            total += len(await llm_cost.check_service(
                pool, service_name, hour, now, channels, renotify_after, llm_cost_min_usd
            ))
        except Exception:
            logger.exception("LLM cost check failed for service=%s", log_safe(service_name))
    logger.info("Reqly collector: hourly alert check for %s -> %d notifications", hour.isoformat(), total)
    return total
