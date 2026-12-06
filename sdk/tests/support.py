"""Helpers shared by the integration tests (pytest puts tests/ on sys.path)."""

import time


def shipped_events(client, batches):
    """Flushes the client's buffer and returns every event the fake collector got."""
    client._buffer.flush()
    time.sleep(0.1)
    return [e for b in batches for e in b["events"]]


def summary(events):
    """(method, route, status, error) of each event, for compact asserts."""
    return [(e["method"], e["route"], e["status_code"], e["error"]) for e in events]
