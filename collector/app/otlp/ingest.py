"""Storing mapped OTLP spans: the part OTLP/HTTP and OTLP/gRPC share."""

from __future__ import annotations

from datetime import datetime, timezone

from ..auth import Principal, writable_service
from ..config import settings
from ..consumers.cap import consumer_cap
from ..db.late_data import event_time_problem
from ..db.late_data import tracker as late_data_tracker
from ..db.pool import get_pool
from ..db.queries import EVENT_COLUMNS, insert_events, insert_llm_splits, record_deployments, row_time
from ..observability import INGEST_EVENTS
from .mapping import MappingResult

_SERVICE_INDEX = EVENT_COLUMNS.index("service_name")
_CONSUMER_INDEX = EVENT_COLUMNS.index("consumer_id")
_EVENT_ID_INDEX = EVENT_COLUMNS.index("event_id")

# Compressed request bodies are capped before reading, decompressed ones
# while inflating, so a small gzip bomb can't exhaust memory.
MAX_BODY_BYTES = 8 * 1024 * 1024
MAX_EVENTS_PER_REQUEST = 10_000


class TooManySpans(ValueError):
    def __init__(self) -> None:
        super().__init__(f"more than {MAX_EVENTS_PER_REQUEST} HTTP server spans in one request")


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def _cap_consumers(pool, rows: list[tuple]) -> list[tuple]:
    """The per-service daily cap on distinct consumers, as on /v1/ingest."""
    by_service: dict[str, list[int]] = {}
    for i, row in enumerate(rows):
        if row[_CONSUMER_INDEX] is not None:
            by_service.setdefault(row[_SERVICE_INDEX], []).append(i)
    rows = list(rows)
    for service, indexes in by_service.items():
        capped = await consumer_cap.apply(
            pool, service, [(row_time(rows[i]), rows[i][_CONSUMER_INDEX]) for i in indexes],
            settings.consumer_limit_per_day,
        )
        for i, consumer in zip(indexes, capped):
            fields = list(rows[i])
            fields[_CONSUMER_INDEX] = consumer
            rows[i] = tuple(fields)
    return rows


async def store(principal: Principal, result: MappingResult, transport: str) -> None:
    """Rejects spans of services the key may not write, or too old or too far
    ahead, then stores the rest. Raises TooManySpans before storing anything."""
    now = _now()
    accepted = []
    writable: dict[str, bool] = {}
    for row in result.rows:
        service = row[_SERVICE_INDEX]
        if service not in writable:
            writable[service] = await writable_service(principal, service)
        problem = (
            event_time_problem(row_time(row), now)
            or (None if writable[service] else f"service {service!r} belongs to another project")
        )
        if problem:
            result.reject(problem)
        else:
            accepted.append(row)
    result.rows = accepted
    if len(result.rows) > MAX_EVENTS_PER_REQUEST:
        raise TooManySpans()

    if result.rows:
        pool = get_pool()
        result.rows = await _cap_consumers(pool, result.rows)
        await insert_events(pool, result.rows)
        kept = {row[_EVENT_ID_INDEX] for row in result.rows}
        await insert_llm_splits(pool, [split for split in result.llm_splits if split[1] in kept])
        await record_deployments(pool, result.rows)
        late_data_tracker.note(min(row_time(r) for r in result.rows))

    INGEST_EVENTS.labels(transport, "accepted").inc(len(result.rows))
    INGEST_EVENTS.labels(transport, "rejected").inc(result.rejected)
