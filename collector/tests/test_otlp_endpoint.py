import gzip
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceResponse

from app.main import app
from app.otlp import ingest as otlp_ingest
from app.routers import otlp as otlp_module

FIXTURES = Path(__file__).parent / "fixtures" / "otlp"
KEY = {"X-Reqly-Key": "demo-key"}
RECORDED_AT = datetime(2026, 10, 9, 15, 0, tzinfo=timezone.utc)


@pytest.fixture
def client(monkeypatch):
    captured = []

    async def fake_insert(pool, rows):
        captured.extend(rows)

    async def fake_deployments(pool, rows):
        pass

    monkeypatch.setattr(otlp_ingest, "get_pool", object)

    async def any_service(principal, service):
        return True  # project ownership is covered by tests/test_projects_db.py

    monkeypatch.setattr(otlp_ingest, "writable_service", any_service)
    monkeypatch.setattr(otlp_ingest, "insert_events", fake_insert)
    monkeypatch.setattr(otlp_ingest, "record_deployments", fake_deployments)
    # The fixtures are real exports with fixed timestamps; judge their age as
    # of when they were recorded, so the tests don't expire.
    monkeypatch.setattr(otlp_ingest, "_now", lambda: RECORDED_AT)
    c = TestClient(app)
    c.captured = captured
    return c


def _post(client, body, content_type, headers=None):
    return client.post(
        "/otlp/v1/traces", content=body,
        headers={"Content-Type": content_type, **KEY, **(headers or {})},
    )


def test_requires_ingest_key(client):
    r = client.post("/otlp/v1/traces", content=b"{}", headers={"Content-Type": "application/json"})
    assert r.status_code == 401


def test_rejects_unknown_content_type(client):
    assert _post(client, b"x", "text/plain").status_code == 415


def test_protobuf_export(client):
    body = (FIXTURES / "express_http_protobuf.bin").read_bytes()
    r = _post(client, body, "application/x-protobuf")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/x-protobuf"
    response = ExportTraceServiceResponse()
    response.ParseFromString(r.content)
    assert response.partial_success.rejected_spans == 0
    assert len(client.captured) == 4


def test_gzipped_json_export(client):
    body = gzip.compress((FIXTURES / "express_http_json.json").read_bytes())
    r = _post(client, body, "application/json", {"Content-Encoding": "gzip"})
    assert r.status_code == 200
    assert r.json() == {}
    assert len(client.captured) == 4


def test_partial_success_reports_rejected_spans(client):
    payload = {"resourceSpans": [{"resource": {"attributes": []}, "scopeSpans": [{"spans": [{
        "traceId": "5b8efff798038103d269b633813fc60c", "spanId": "eee19b7ec3c1b174", "kind": 2,
        "startTimeUnixNano": "1", "endTimeUnixNano": "2",
        "attributes": [{"key": "http.request.method", "value": {"stringValue": "GET"}}],
    }]}]}]}
    r = _post(client, json.dumps(payload).encode(), "application/json")
    assert r.status_code == 200
    assert r.json()["partialSuccess"]["rejectedSpans"] == "1"
    assert client.captured == []


def test_invalid_bodies_are_400(client):
    assert _post(client, b"not json", "application/json").status_code == 400
    assert _post(client, b"\xff\xff\xff", "application/x-protobuf").status_code == 400
    assert _post(client, b"not gzip", "application/json", {"Content-Encoding": "gzip"}).status_code == 400


def test_json_of_the_wrong_shape_is_400_not_500(client):
    for body in (
        {"resourceSpans": [None]},
        {"resourceSpans": "x"},
        {"resourceSpans": [{"scopeSpans": [{"spans": [7]}]}]},
        {"resourceSpans": [{"resource": "x"}]},
        {"resourceSpans": [{"scopeSpans": [{"spans": [{"attributes": [{"key": "k", "value": 1}]}]}]}]},
        {"resourceSpans": [{"scopeSpans": [{"spans": [{"status": "ERROR"}]}]}]},
    ):
        res = _post(client, json.dumps(body).encode(), "application/json")
        assert res.status_code == 400 and res.json()["detail"].startswith("invalid OTLP JSON: ")


def _span(**fields) -> dict:
    return {"resourceSpans": [{"scopeSpans": [{"spans": [{"name": "GET /x", **fields}]}]}]}


@pytest.mark.parametrize(("body", "field"), [
    (_span(attributes=[{"key": [], "value": {"stringValue": "x"}}]), "an attribute key"),
    (_span(traceId=7), "traceId"),
    (_span(spanId={"a": 1}), "spanId"),
    (_span(parentSpanId=[1]), "parentSpanId"),
    (_span(kind={"a": 1}), "kind"),
    (_span(status={"code": [2]}), "status.code"),
    (_span(kind=True), "kind"),
])
def test_a_field_of_the_wrong_type_is_400_naming_it(client, body, field):
    # each was a TypeError, so a 500, found by fuzzing a real export
    res = _post(client, json.dumps(body).encode(), "application/json")
    assert res.status_code == 400 and field in res.json()["detail"], res.text


def test_gzip_bomb_is_refused(client):
    bomb = gzip.compress(b"{" + b" " * (40 * 1024 * 1024) + b"}")
    r = _post(client, bomb, "application/json", {"Content-Encoding": "gzip"})
    assert r.status_code == 413


def _span_at(ts: datetime, span_id: str) -> dict:
    nanos = str(int(ts.timestamp() * 1e9))
    return {
        "traceId": "0" * 31 + "1", "spanId": span_id, "name": "GET /a", "kind": 2,
        "startTimeUnixNano": nanos, "endTimeUnixNano": nanos,
        "attributes": [
            {"key": "http.request.method", "value": {"stringValue": "GET"}},
            {"key": "http.route", "value": {"stringValue": "/a"}},
            {"key": "http.response.status_code", "value": {"intValue": "200"}},
        ],
    }


def test_spans_too_old_or_in_the_future_are_rejected(client):
    payload = {"resourceSpans": [{
        "resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "svc"}}]},
        "scopeSpans": [{"spans": [
            _span_at(RECORDED_AT - timedelta(minutes=5), "a" * 16),
            _span_at(RECORDED_AT - timedelta(days=20), "b" * 16),
            _span_at(RECORDED_AT + timedelta(hours=1), "c" * 16),
        ]}],
    }]}
    r = _post(client, json.dumps(payload).encode(), "application/json")
    assert r.status_code == 200
    partial = r.json()["partialSuccess"]
    assert partial["rejectedSpans"] == "2"
    assert "older than 13 days" in partial["errorMessage"] and "in the future" in partial["errorMessage"]
    assert len(client.captured) == 1


def test_otlp_consumers_are_hashed_and_capped(client, monkeypatch):
    import dataclasses
    import json as _json

    from app.config import settings
    from app.db.queries import EVENT_COLUMNS

    seen = []

    async def cap(pool, service, pairs, limit):
        seen.append((service, [c for _, c in pairs], limit))
        return ["__other__" for _ in pairs]  # the cap kicked in

    monkeypatch.setattr(otlp_ingest.consumer_cap, "apply", cap)
    monkeypatch.setattr(otlp_ingest, "_now", lambda: datetime.now(timezone.utc))
    monkeypatch.setattr(otlp_module, "settings", dataclasses.replace(settings, consumer_salt="s3cret"))

    now = str(int(datetime.now(timezone.utc).timestamp() * 1e9))
    span = {
        "traceId": "5b8efff798038103d269b633813fc60c", "spanId": "eee19b7ec3c1b174", "kind": 2,
        "startTimeUnixNano": now, "endTimeUnixNano": now,
        "attributes": [
            {"key": "http.request.method", "value": {"stringValue": "GET"}},
            {"key": "http.response.status_code", "value": {"intValue": "200"}},
            {"key": "http.route", "value": {"stringValue": "/a"}},
            {"key": "enduser.id", "value": {"stringValue": "alice@example.com"}},
        ],
    }
    body = {"resourceSpans": [{"resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "svc"}}]},
                               "scopeSpans": [{"spans": [span]}]}]}
    assert _post(client, _json.dumps(body).encode(), "application/json").status_code == 200
    (service, consumers, limit), = seen
    assert service == "svc" and len(consumers[0]) == 16 and "alice" not in consumers[0]
    assert client.captured[0][EVENT_COLUMNS.index("consumer_id")] == "__other__"
