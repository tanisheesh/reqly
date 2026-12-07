"""Seeding a newly added aggregate at start-up (skipped without TimescaleDB)."""

import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.db import late_data, queries
from app.db import pool as pool_module
from tests.test_queries_db import _db_reachable

pytestmark = pytest.mark.skipif(not _db_reachable(), reason="TimescaleDB not reachable")


def test_a_new_real_time_view_is_seeded_although_it_shows_raw_rows(monkeypatch):
    """A real-time view added WITH NO DATA (as migration 016 adds
    consumer_totals_1hour) shows the raw rows past its watermark, but its
    storage is empty: start-up must still queue the backfill."""
    view = f"test_seed_{uuid.uuid4().hex[:8]}"
    service = f"test-seed-{uuid.uuid4().hex[:8]}"

    async def run():
        pool = await pool_module.create_pool()
        try:
            await queries.insert_events(pool, [queries.event_row(
                event_id=str(uuid.uuid4()), time=datetime.now(timezone.utc) - timedelta(hours=5),
                service_name=service, method="GET", route="/x", status_code=200, duration_ms=1.0,
                is_error=False, error_type=None, host="h",
            )])
            await pool.execute(
                f"""CREATE MATERIALIZED VIEW {view}
                    WITH (timescaledb.continuous, timescaledb.materialized_only = false) AS
                    SELECT time_bucket('1 hour', time) AS bucket, count(*) FROM request_events
                    WHERE service_name = '{service}' GROUP BY bucket WITH NO DATA"""
            )
            assert await pool.fetchval(f"SELECT EXISTS (SELECT 1 FROM {view})")  # looks full

            async def only_the_new_view(conn, include_legacy=False):
                return ((view, timedelta(hours=1)),)

            monkeypatch.setattr(late_data, "existing_aggregates", only_the_new_view)
            return await late_data.seed_empty_aggregates(pool, late_data.LateDataTracker())
        finally:
            await pool.execute(f"DROP MATERIALIZED VIEW IF EXISTS {view}")
            await pool.execute("DELETE FROM request_events WHERE service_name = $1", service)
            await pool_module.close_pool()

    assert asyncio.run(run()) is True
