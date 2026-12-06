"""What exists to query (services, routes, environments) and the window and
view choices every read shares."""

from __future__ import annotations

import asyncpg

_WINDOW_TO_INTERVAL = {
    "1h": "1 hour",
    "6h": "6 hours",
    "24h": "24 hours",
    "7d": "7 days",
}


def interval_for_window(window: str) -> str:
    try:
        return _WINDOW_TO_INTERVAL[window]
    except KeyError:
        raise ValueError(f"unsupported window: {window!r}")


# Chart resolution per window when reading the sketch aggregate: sketches
# merge exactly across time, so long windows are re-bucketed instead of
# shipping 10k one-minute points for 7 days.
WINDOW_TO_BUCKET = {
    "1h": "1 minute",
    "6h": "5 minutes",
    "24h": "15 minutes",
    "7d": "1 hour",
}

_sketches_available: bool | None = None


async def sketches_available(pool: asyncpg.Pool) -> bool:
    """True when migration 003 created api_latency_1min (TimescaleDB Toolkit
    installed). Cached once known to be True; re-checked while False so a
    collector started before the migration picks it up without a restart."""
    global _sketches_available
    if not _sketches_available:
        _sketches_available = bool(
            await pool.fetchval("SELECT to_regclass('api_latency_1min') IS NOT NULL")
        )
    return _sketches_available


def latency_view(sketches: bool) -> str:
    return "api_latency_1min" if sketches else "route_latency_1min"


async def list_services(pool: asyncpg.Pool) -> list[str]:
    # Query the 90-day aggregate instead of the 14-day raw events table so
    # services that have been quiet for >2 weeks remain visible in the dropdown.
    view = latency_view(await sketches_available(pool))
    rows = await pool.fetch(f"SELECT DISTINCT service_name FROM {view} ORDER BY service_name")
    return [r["service_name"] for r in rows]


async def list_routes(pool: asyncpg.Pool, service_name: str) -> list[str]:
    view = latency_view(await sketches_available(pool))
    rows = await pool.fetch(
        f"SELECT DISTINCT route FROM {view} WHERE service_name = $1 ORDER BY route", service_name
    )
    return [r["route"] for r in rows]


async def list_environments(pool: asyncpg.Pool, service_name: str) -> list[str]:
    """Environments the service reported in the last 90 days. Needs the
    sketch aggregate, which keeps the environment; none without it."""
    if not await sketches_available(pool):
        return []
    rows = await pool.fetch(
        """
        SELECT DISTINCT environment FROM api_latency_1min
        WHERE service_name = $1 AND environment IS NOT NULL AND environment <> ''
        ORDER BY environment
        """,
        service_name,
    )
    return [r["environment"] for r in rows]


class EnvironmentFilterUnavailable(Exception):
    """Filtering by environment needs api_latency_1min (TimescaleDB Toolkit)."""


async def sketches_or_no_environment(pool: asyncpg.Pool, environment: str | None) -> bool:
    """sketches_available(), refusing an environment filter without them:
    the older views don't keep the environment."""
    sketches = await sketches_available(pool)
    if environment and not sketches:
        raise EnvironmentFilterUnavailable()
    return sketches
