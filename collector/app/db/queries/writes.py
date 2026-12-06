"""Writes on the ingest path: request events, LLM usage splits and deploy markers."""

from __future__ import annotations

from datetime import datetime

import asyncpg

# Column order for insert_events rows. Build rows with event_row() rather
# than positional tuples so a new column can't silently shift values.
EVENT_COLUMNS: tuple[str, ...] = (
    "event_id",
    "time",
    "service_name",
    "method",
    "route",
    "status_code",
    "duration_ms",
    "is_error",
    "error_type",
    "host",
    "release",
    "environment",
    "consumer_id",
    "request_bytes",
    "response_bytes",
    "llm_model",
    "llm_input_tokens",
    "llm_output_tokens",
    "trace_id",
)
_TIME_INDEX = EVENT_COLUMNS.index("time")

# Postgres type of each EVENT_COLUMNS entry, for the unnest() bulk insert.
_COLUMN_TYPES = (
    "uuid", "timestamptz", "text", "text", "text", "smallint", "float8", "boolean", "text", "text",
    "text", "text", "text", "bigint", "bigint", "text", "integer", "integer", "text",
)
assert len(_COLUMN_TYPES) == len(EVENT_COLUMNS)

# One statement per batch: each column travels as one array and unnest()
# turns them back into rows -- a single round trip, with no temp table (which
# would churn the system catalog on every batch) and the same dedup on event_id.
_INSERT_EVENTS_SQL = f"""
INSERT INTO request_events ({", ".join(EVENT_COLUMNS)})
SELECT * FROM unnest({", ".join(f"${i}::{t}[]" for i, t in enumerate(_COLUMN_TYPES, start=1))})
ON CONFLICT (time, event_id) DO NOTHING
"""


def event_row(**values) -> tuple:
    """One insert_events row. Required: every v1 column; the v2 columns
    (release, environment, consumer_id, bytes, llm_*) default to NULL."""
    unknown = set(values) - set(EVENT_COLUMNS)
    if unknown:
        raise TypeError(f"unknown event columns: {sorted(unknown)}")
    return tuple(values.get(column) for column in EVENT_COLUMNS)


def row_time(row: tuple) -> datetime:
    return row[_TIME_INDEX]


async def insert_events(pool: asyncpg.Pool, rows: list[tuple]) -> None:
    """Bulk insert in one statement (unnest). `rows` come from event_row().
    event_id is the dedup key (ON CONFLICT DO NOTHING) so a batch retried by
    the SDK's shipper after a timeout can't double-count events that
    actually succeeded server-side.
    """
    if not rows:
        return
    columns = [list(column) for column in zip(*rows)]
    await pool.execute(_INSERT_EVENTS_SQL, *columns)


_INSERT_LLM_SPLITS_SQL = """
INSERT INTO llm_usage_splits (time, event_id, service_name, route, llm_model, input_tokens, output_tokens)
SELECT * FROM unnest($1::timestamptz[], $2::uuid[], $3::text[], $4::text[], $5::text[], $6::bigint[], $7::bigint[])
ON CONFLICT (time, event_id, llm_model) DO NOTHING
"""


async def insert_llm_splits(pool: asyncpg.Pool, rows: list[tuple]) -> None:
    """Rows from app.llm.splits.split_rows(), for the events just inserted."""
    if not rows:
        return
    await pool.execute(_INSERT_LLM_SPLITS_SQL, *[list(column) for column in zip(*rows)])


_UPSERT_DEPLOYMENT_SQL = """
INSERT INTO deployments (service_name, environment, release, first_seen_at, last_seen_at)
VALUES ($1, $2, $3, $4, $5)
ON CONFLICT (service_name, environment, release) DO UPDATE
SET first_seen_at = LEAST(deployments.first_seen_at, EXCLUDED.first_seen_at),
    last_seen_at  = GREATEST(deployments.last_seen_at, EXCLUDED.last_seen_at)
"""


async def upsert_deployment(pool: asyncpg.Pool, service: str, environment: str, release: str, at: datetime) -> dict:
    """One explicit deploy marker (POST /v1/deployments)."""
    row = await pool.fetchrow(
        _UPSERT_DEPLOYMENT_SQL + " RETURNING service_name, environment, release, first_seen_at, last_seen_at",
        service, environment, release, at, at,
    )
    return dict(row)


async def record_deployments(pool: asyncpg.Pool, rows: list[tuple]) -> None:
    """Upserts one deployments row per (service, environment, release) in
    the batch, widening its first/last-seen range. Rows without a release
    are ignored."""
    service_i = EVENT_COLUMNS.index("service_name")
    env_i = EVENT_COLUMNS.index("environment")
    release_i = EVENT_COLUMNS.index("release")

    seen: dict[tuple[str, str, str], list[datetime]] = {}
    for row in rows:
        if not row[release_i]:
            continue
        key = (row[service_i], row[env_i] or "", row[release_i])
        ts = row_time(row)
        span = seen.get(key)
        if span is None:
            seen[key] = [ts, ts]
        else:
            span[0] = min(span[0], ts)
            span[1] = max(span[1], ts)
    if not seen:
        return
    async with pool.acquire() as conn:
        await conn.executemany(
            _UPSERT_DEPLOYMENT_SQL,
            [(svc, env, rel, first, last) for (svc, env, rel), (first, last) in seen.items()],
        )
