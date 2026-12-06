"""Fixtures shared by the database tests."""

import pytest

from app.db import queries


@pytest.fixture(params=["sketches", "percentile_cont"])
def aggregate_mode(request, monkeypatch):
    """Runs a test against both query paths: the Toolkit sketch aggregates and
    the fallbacks used when the Toolkit isn't installed."""
    if request.param == "percentile_cont":
        async def no_sketches(pool):
            return False

        # Both lookups: callers use queries.sketches_available, the query
        # modules the one in catalog.
        monkeypatch.setattr(queries, "sketches_available", no_sketches)
        monkeypatch.setattr(queries.catalog, "sketches_available", no_sketches)
    return request.param
