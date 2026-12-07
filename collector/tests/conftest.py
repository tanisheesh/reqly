"""Fixtures shared by the database tests."""

import asyncio
from functools import cache

import asyncpg
import pytest

from app.config import settings
from app.db import queries


@cache
def _toolkit_installed() -> bool:
    """Whether the queries will take the sketch path: the database can
    install the TimescaleDB Toolkit, which migration 003 then does. Asked as
    the migration asks, so a fresh database whose migrations haven't run yet
    gets the same answer. False when there is no database (those tests skip)."""
    async def probe():
        conn = await asyncpg.connect(settings.database_url, timeout=3)
        try:
            return await conn.fetchval("SELECT EXISTS (SELECT 1 FROM pg_available_extensions WHERE name = 'timescaledb_toolkit')")
        finally:
            await conn.close()

    try:
        return bool(asyncio.run(probe()))
    except (OSError, asyncpg.PostgresError, asyncio.TimeoutError):
        return False


@pytest.fixture(params=["sketches", "percentile_cont"])
def aggregate_mode(request, monkeypatch):
    """Runs a test against both query paths: the Toolkit sketch aggregates and
    the fallbacks used when the Toolkit isn't installed. Returns the path the
    queries take: "percentile_cont" twice on a database without the Toolkit."""
    if request.param == "percentile_cont":
        async def no_sketches(pool):
            return False

        # Both lookups: callers use queries.sketches_available, the query
        # modules the one in catalog.
        monkeypatch.setattr(queries, "sketches_available", no_sketches)
        monkeypatch.setattr(queries.catalog, "sketches_available", no_sketches)
        return request.param
    return "sketches" if _toolkit_installed() else "percentile_cont"
