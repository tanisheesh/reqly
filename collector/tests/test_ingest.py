"""POST /v1/ingest: keys, batches, encodings, LLM usage and size limits."""

import gzip
import json

import pytest

from tests.ingest_support import make_client, valid_event


@pytest.fixture
def client(monkeypatch):
    return make_client(monkeypatch)


def test_ingest_rejects_missing_api_key(client):
    response = client.post(
        "/v1/ingest", json={"service_name": "svc", "events": [valid_event()]}
    )
    assert response.status_code == 401


def test_ingest_accepts_valid_batch(client):
    response = client.post(
        "/v1/ingest",
        headers={"X-Reqly-Key": "demo-key"},
        json={"service_name": "svc", "events": [valid_event(), valid_event()]},
    )
    assert response.status_code == 200
    body = response.json()
    assert body == {"accepted": 2, "rejected": 0}
    assert len(client.captured_rows) == 2


def test_ingest_partial_acceptance_drops_only_bad_events(client):
    good = valid_event()
    bad = valid_event(duration_ms=-5)  # fails clamp_duration validator
    response = client.post(
        "/v1/ingest",
        headers={"X-Reqly-Key": "demo-key"},
        json={"service_name": "svc", "events": [good, bad]},
    )
    assert response.status_code == 200
    body = response.json()
    assert (body["accepted"], body["rejected"]) == (1, 1)
    assert body["reasons"] == ["duration_ms: Value error, duration_ms out of plausible range"]
    assert len(client.captured_rows) == 1


def test_ingest_accepts_a_gzip_body(client):
    batch = {"service_name": "svc", "events": [valid_event() for _ in range(3)]}
    response = client.post(
        "/v1/ingest",
        headers={"X-Reqly-Key": "demo-key", "Content-Type": "application/json", "Content-Encoding": "gzip"},
        content=gzip.compress(json.dumps(batch).encode()),
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"accepted": 3, "rejected": 0}


def test_ingest_rejects_bad_or_unknown_encodings(client):
    headers = {"X-Reqly-Key": "demo-key", "Content-Type": "application/json"}
    body = json.dumps({"service_name": "svc", "events": [valid_event()]}).encode()
    r = client.post("/v1/ingest", headers={**headers, "Content-Encoding": "gzip"}, content=body)
    assert r.status_code == 400 and r.json()["detail"] == "invalid gzip body"
    r = client.post("/v1/ingest", headers={**headers, "Content-Encoding": "br"}, content=body)
    assert r.status_code == 415


def test_llm_usage_sets_the_totals_and_splits_the_tokens(client):
    from app.db.queries import EVENT_COLUMNS

    multi = valid_event(
        llm_model="ignored", llm_input_tokens=1, llm_output_tokens=1,  # recomputed from llm_usage
        llm_usage=[
            {"model": "gpt-4o-mini", "input_tokens": 400, "output_tokens": 40},
            {"model": "gpt-4o", "input_tokens": 1000, "output_tokens": 300},
            {"model": "gpt-4o-mini", "input_tokens": 100},  # same model twice: merged
        ],
    )
    single = valid_event(llm_usage=[{"model": "claude-haiku", "input_tokens": 9, "output_tokens": 1}])
    response = client.post(
        "/v1/ingest", headers={"X-Reqly-Key": "demo-key"}, json={"service_name": "svc", "events": [multi, single]},
    )
    assert response.json() == {"accepted": 2, "rejected": 0}
    rows = [dict(zip(EVENT_COLUMNS, r)) for r in client.captured_rows]
    assert [(r["llm_model"], r["llm_input_tokens"], r["llm_output_tokens"]) for r in rows] == [
        ("gpt-4o", 1500, 340), ("claude-haiku", 9, 1),
    ]
    assert [(s[1], s[4], s[5], s[6]) for s in client.split_rows] == [
        (multi["event_id"], "gpt-4o", -500, -40),
        (multi["event_id"], "gpt-4o-mini", 500, 40),
    ]


def test_llm_usage_is_validated_per_event(client):
    too_many = valid_event(llm_usage=[{"model": f"m{i}", "input_tokens": 1} for i in range(17)])
    negative = valid_event(llm_usage=[{"model": "m", "input_tokens": -1}])
    response = client.post(
        "/v1/ingest", headers={"X-Reqly-Key": "demo-key"},
        json={"service_name": "svc", "events": [too_many, negative, valid_event()]},
    )
    assert (response.json()["accepted"], response.json()["rejected"]) == (1, 2)


def test_ingest_rejects_oversized_route(client):
    response = client.post(
        "/v1/ingest",
        headers={"X-Reqly-Key": "demo-key"},
        json={
            "service_name": "svc",
            "events": [valid_event(), valid_event(route="/" + "x" * 600)],
        },
    )
    assert response.status_code == 200
    assert (response.json()["accepted"], response.json()["rejected"]) == (1, 1)


def test_ingest_rejects_oversized_service_name(client):
    response = client.post(
        "/v1/ingest",
        headers={"X-Reqly-Key": "demo-key"},
        json={"service_name": "s" * 200, "events": [valid_event()]},
    )
    assert response.status_code == 422


def test_read_key_cannot_ingest(client):
    from app.config import settings

    assert settings.read_key != settings.ingest_key
    response = client.post(
        "/v1/ingest",
        headers={"X-Reqly-Key": settings.read_key},
        json={"service_name": "svc", "events": [valid_event()]},
    )
    # a valid key without the ingest scope: 403, as everywhere (401 is an unknown key)
    assert (response.status_code, response.json()) == (403, {"detail": "this key can't ingest"})
