"""The ingest test client: POST /v1/ingest with the database writes captured
in memory instead of sent to TimescaleDB."""

import uuid
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.db.queries import EVENT_COLUMNS
from app.main import app
from app.routers import ingest as ingest_module


class FakePool:
    pass


def make_client(monkeypatch):
    """A TestClient whose captured_rows, split_rows and deployment_rows hold what
    the endpoint would have written."""
    captured_rows = []

    async def fake_insert_events(pool, rows):
        captured_rows.extend(rows)

    monkeypatch.setattr(ingest_module, "get_pool", FakePool)

    async def any_service(principal, service):
        return True  # project ownership is covered by tests/test_projects_db.py

    monkeypatch.setattr(ingest_module, "writable_service", any_service)
    monkeypatch.setattr(ingest_module, "insert_events", fake_insert_events)

    async def fake_insert_llm_splits(pool, rows):
        test_client.split_rows.extend(rows)

    monkeypatch.setattr(ingest_module, "insert_llm_splits", fake_insert_llm_splits)

    async def fake_record_deployments(pool, rows):
        test_client.deployment_rows.extend(rows)

    monkeypatch.setattr(ingest_module, "record_deployments", fake_record_deployments)

    test_client = TestClient(app)
    test_client.captured_rows = captured_rows
    test_client.deployment_rows = []
    test_client.split_rows = []
    return test_client


def valid_event(**overrides):
    event = {
        "event_id": str(uuid.uuid4()),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "method": "GET",
        "route": "/users/{id}",
        "status_code": 200,
        "duration_ms": 42.5,
        "error": False,
        "error_type": None,
        "host": "container-1",
    }
    event.update(overrides)
    return event


def column(row, name):
    """One column of a captured request_events row."""
    return row[EVENT_COLUMNS.index(name)]
