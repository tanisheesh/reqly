"""Every ingest path enforces the same per-event limits (app/event_limits.py)."""

from app import event_limits, proxylogs
from app.otlp import genai, mapping
from app.routers import ingest


def test_the_ingest_paths_share_one_set_of_limits():
    for module in (ingest, mapping, genai, proxylogs):
        for name in dir(module):
            if name.startswith("MAX_") and hasattr(event_limits, name):
                assert getattr(module, name) is getattr(event_limits, name), (module.__name__, name)
    assert ingest.MAX_ROUTE_LEN == mapping.MAX_ROUTE_LEN == 512
    assert proxylogs.MAX_DURATION_MS == ingest.MAX_DURATION_MS == 300_000
