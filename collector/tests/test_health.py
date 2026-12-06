"""GET /v1/health and /v1/ready: unauthenticated, never cached, the toolkit's
health shape (status, service, version, uptimeSeconds, timestamp, checks)."""

from datetime import datetime

from fastapi.testclient import TestClient

from app import __version__
from app.main import app
from app.routers import health

client = TestClient(app)


class _Pool:
    def __init__(self, up: bool):
        self.up = up

    async def fetchval(self, sql):
        if not self.up:
            raise ConnectionError("db down")
        return 1


def test_health_is_uncached_and_reports_the_process():
    res = client.get("/v1/health")
    assert res.status_code == 200
    assert "no-store" in res.headers["cache-control"]
    body = res.json()
    assert body["status"] == "ok"
    assert body["service"] == "reqly-collector"
    assert body["version"] == __version__
    assert body["uptimeSeconds"] >= 0
    assert datetime.fromisoformat(body["timestamp"].replace("Z", "+00:00")).tzinfo is not None
    assert body["checks"] == {"app": "ok"}


def test_ready_reports_the_database(monkeypatch):
    monkeypatch.setattr(health, "get_pool", lambda: _Pool(True))
    res = client.get("/v1/ready")
    assert res.status_code == 200
    assert "no-store" in res.headers["cache-control"]
    assert res.json()["status"] == "ready"


def test_ready_is_503_without_the_database_and_leaks_nothing(monkeypatch):
    monkeypatch.setattr(health, "get_pool", lambda: _Pool(False))
    res = client.get("/v1/ready")
    assert res.status_code == 503
    body = res.json()
    assert body["status"] == "unavailable" and body["checks"]["database"] == "error"
    assert "db down" not in res.text


def test_health_needs_no_key_even_with_a_wrong_one():
    assert client.get("/v1/health", headers={"X-Reqly-Key": "wrong"}).status_code == 200
