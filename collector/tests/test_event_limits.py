"""Every ingest path enforces the same per-event limits (app/event_limits.py)."""

import pytest
from pydantic import ValidationError

from app import event_limits, proxylogs
from app.otlp import genai, mapping
from app.routers import ingest


def test_the_ingest_paths_share_one_set_of_limits():
    for module in (ingest, mapping, genai, proxylogs):
        for name in dir(module):
            if name.startswith("MAX_") and hasattr(event_limits, name):
                assert getattr(module, name) is getattr(event_limits, name), (module.__name__, name)
    assert ingest.MAX_ROUTE_LEN == mapping.MAX_ROUTE_LEN == 512
    assert proxylogs.MAX_DURATION_MS == ingest.MAX_DURATION_MS == 3_600_000


def _event(**over) -> dict:
    event = {
        "event_id": "6f1c2a64-3c1e-4f4e-9b8a-0d6a3b1c2d3e", "timestamp": "2026-12-07T00:00:00+00:00",
        "method": "GET", "route": "/x", "status_code": 200, "duration_ms": 1.0, "error": False,
    }
    return {**event, **over}


def test_a_duration_that_is_not_a_number_is_rejected():
    for bad in (float("nan"), float("inf"), -1.0):
        with pytest.raises(ValidationError):
            ingest.EventIn.model_validate(_event(duration_ms=bad))


def test_long_streams_up_to_an_hour_are_kept():
    # A 30-minute download or server-sent-events stream is a real request, not corrupt data.
    assert ingest.EventIn.model_validate(_event(duration_ms=30 * 60_000.0)).duration_ms == 1_800_000
    assert ingest.EventIn.model_validate(_event(duration_ms=3_600_000.0)).duration_ms == 3_600_000
    with pytest.raises(ValidationError):
        ingest.EventIn.model_validate(_event(duration_ms=3_600_001.0))
