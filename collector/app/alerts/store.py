"""Reads of the alerts and alert_mutes tables for the API."""

from __future__ import annotations

import json

import asyncpg


async def list_alerts(
    pool: asyncpg.Pool, service_name: str | None, status: str, limit: int, services: list[str] | None,
) -> list[dict]:
    """Open alerts (status "open") or all of them, newest first. `services`
    None means every service; a list limits the result to those."""
    rows = await pool.fetch(
        """
        SELECT a.id, a.kind, a.service_name, a.route, a.opened_at, a.first_hour, a.last_hour, a.resolved_at,
               a.details, a.acknowledged_at, a.acknowledged_by, a.silenced_until,
               coalesce(a.silenced_until > now(), false) AS silenced,
               EXISTS (
                   SELECT 1 FROM alert_mutes m
                   WHERE m.service_name = a.service_name AND m.muted_until > now()
                     AND (m.route IS NULL OR m.route = a.route) AND (m.kind IS NULL OR m.kind = a.kind)
               ) AS muted
        FROM alerts a
        WHERE ($1::text IS NULL OR a.service_name = $1)
          AND ($2 = 'all' OR a.resolved_at IS NULL)
          AND ($4::text[] IS NULL OR a.service_name = ANY($4::text[]))
        ORDER BY a.opened_at DESC
        LIMIT $3
        """,
        service_name,
        status,
        limit,
        services,
    )
    alerts = []
    for r in rows:
        alert = dict(r)
        if isinstance(alert["details"], str):
            alert["details"] = json.loads(alert["details"])
        alerts.append(alert)
    return alerts


async def alert_service(pool: asyncpg.Pool, alert_id: int) -> str | None:
    """The service an alert belongs to, or None when there is no such alert."""
    return await pool.fetchval("SELECT service_name FROM alerts WHERE id = $1", alert_id)


async def mute_service(pool: asyncpg.Pool, mute_id: int) -> str | None:
    """The service a mute belongs to, or None when there is no such mute."""
    return await pool.fetchval("SELECT service_name FROM alert_mutes WHERE id = $1", mute_id)


async def delete_mute(pool: asyncpg.Pool, mute_id: int) -> None:
    # Deleted, not ended at now(): the check compares with the collector's
    # clock, which can trail the database's.
    await pool.execute("DELETE FROM alert_mutes WHERE id = $1", mute_id)
