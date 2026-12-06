"""The alert state machine shared by the hourly checks (error/latency
anomalies, client errors, LLM cost): one service and hour's detections
open, update and resolve its alerts of one kind."""

from __future__ import annotations

import json
from datetime import datetime, timedelta

import asyncpg

from . import notifier

# The same weekday-hour in this many previous weeks is the baseline.
BASELINE_WEEKS = 8
RESOLVE_AFTER = timedelta(hours=2)


def _alert_payload(row) -> dict:
    details = row["details"]
    if isinstance(details, str):
        details = json.loads(details)
    return {
        "id": row["id"],
        "kind": row["kind"],
        "service_name": row["service_name"],
        "route": row["route"],
        "opened_at": row["opened_at"].isoformat(),
        "first_hour": row["first_hour"].isoformat(),
        "last_hour": row["last_hour"].isoformat(),
        "resolved_at": row["resolved_at"].isoformat() if row["resolved_at"] else None,
        "details": details,
    }


async def apply_detections(
    pool: asyncpg.Pool,
    service_name: str,
    hour: datetime,
    anomalies: list[dict],
    now: datetime,
    renotify_after: timedelta,
    kind: str = "anomaly",
) -> list[tuple[str, dict]]:
    """Opens/updates/resolves alerts of one kind for one service and hour.
    Returns the (event, alert) notifications to send. Pure DB state machine
    -- no I/O to notification channels -- so it can be tested on its own."""
    events: list[tuple[str, dict]] = []
    detected = {a["route"]: a for a in anomalies}
    async with pool.acquire() as conn:
        async with conn.transaction():
            open_alerts = {
                r["route"]: r
                for r in await conn.fetch(
                    "SELECT * FROM alerts WHERE service_name = $1 AND kind = $2 "
                    "AND resolved_at IS NULL FOR UPDATE",
                    service_name, kind,
                )
            }
            for route, anomaly in detected.items():
                existing = open_alerts.get(route)
                if existing is None:
                    row = await conn.fetchrow(
                        """
                        INSERT INTO alerts (service_name, route, kind, first_hour, last_hour, last_notified_at, details)
                        VALUES ($1, $2, $6, $3, $3, $4, $5::jsonb) RETURNING *
                        """,
                        service_name, route, hour, now, json.dumps(anomaly), kind,
                    )
                    events.append((notifier.OPENED, _alert_payload(row)))
                    continue
                renotify = (
                    existing["last_notified_at"] is None
                    or now - existing["last_notified_at"] >= renotify_after
                )
                row = await conn.fetchrow(
                    """
                    UPDATE alerts
                    SET last_hour = GREATEST(last_hour, $2), details = $3::jsonb,
                        last_notified_at = CASE WHEN $4 THEN $5 ELSE last_notified_at END
                    WHERE id = $1 RETURNING *
                    """,
                    existing["id"], hour, json.dumps(anomaly), renotify, now,
                )
                if renotify:
                    events.append((notifier.STILL_FIRING, _alert_payload(row)))

            for route, existing in open_alerts.items():
                if route in detected:
                    continue
                if hour - existing["last_hour"] >= RESOLVE_AFTER:
                    row = await conn.fetchrow(
                        "UPDATE alerts SET resolved_at = $2 WHERE id = $1 RETURNING *",
                        existing["id"], now,
                    )
                    events.append((notifier.RESOLVED, _alert_payload(row)))
    return events
