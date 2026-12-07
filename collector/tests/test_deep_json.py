"""Hostile JSON: invalid, or nested thousands of levels deep, on every JSON
endpoint is a 4xx with a short detail, never a 500 or a dropped connection;
and a 422 never echoes what was sent."""

import json

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.json_input import MAX_JSON_DEPTH, JSONInputError, check_depth, loads
from app.main import app
from tests.ingest_support import make_client


def _nested(depth: int) -> str:
    return "[" * depth + "]" * depth


def test_loads_reads_ordinary_json():
    assert loads(b'{"a": [1, {"b": null}]}') == {"a": [1, {"b": None}]}


def test_loads_takes_the_depth_limit_and_refuses_one_more():
    assert loads(_nested(MAX_JSON_DEPTH)) is not None
    with pytest.raises(JSONInputError, match="levels deep"):
        loads(_nested(MAX_JSON_DEPTH + 1))


@pytest.mark.parametrize("depth", [MAX_JSON_DEPTH * 20, 200_000])
def test_loads_refuses_nesting_past_the_recursion_limit(depth):
    with pytest.raises(JSONInputError):
        loads(_nested(depth))


def test_loads_refuses_invalid_json_with_its_reason():
    with pytest.raises(JSONInputError, match="Expecting"):
        loads(b"{bad")


def test_check_depth_counts_objects_and_lists_alike():
    check_depth({"a": [{"b": []}]}, limit=4)
    with pytest.raises(JSONInputError):
        check_depth({"a": [{"b": []}]}, limit=3)
    check_depth("not a container", limit=0)


ENDPOINTS = [
    ("POST", "/v1/ingest", settings.ingest_key),
    ("POST", "/otlp/v1/traces", settings.ingest_key),
    ("POST", "/v1/ingest/logs", settings.ingest_key),
    ("POST", "/v1/deployments", settings.ingest_key),
    ("PUT", "/v1/services/svc/openapi", settings.ingest_key),
    ("PUT", "/v1/slos", settings.ingest_key),
    ("POST", "/v1/auth/login", None),
]


@pytest.mark.parametrize("depth", [200, 2_000, 20_000, 200_000])
@pytest.mark.parametrize(("method", "path", "key"), ENDPOINTS)
def test_deeply_nested_bodies_are_a_4xx_everywhere(monkeypatch, method, path, key, depth):
    client = make_client(monkeypatch)  # the ingest path stubbed: nothing reaches a database

    async def any_service(principal, service):
        return True

    monkeypatch.setattr("app.auth.writable_service", any_service)  # the spec upload's claim
    headers = {"Content-Type": "application/json", **({"X-Reqly-Key": key} if key else {})}
    response = client.request(method, path, headers=headers, content=_nested(depth))
    assert 400 <= response.status_code < 500, (path, depth, response.status_code, response.text[:200])
    assert len(response.text) < 2_000  # a short detail, not the payload


def test_a_422_says_where_and_why_without_echoing_the_input():
    client = TestClient(app)
    secret = "rqk_pasted_into_the_wrong_field"
    response = client.post("/v1/ingest", headers={"X-Reqly-Key": settings.ingest_key},
                           json={"service_name": "svc", "events": secret})
    assert response.status_code == 422
    assert secret not in response.text
    error = response.json()["detail"][0]
    assert set(error) == {"loc", "msg", "type"} and error["loc"] == ["body", "events"]
    assert json.loads(response.text)  # plain JSON
