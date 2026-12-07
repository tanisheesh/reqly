"""OTLP/gRPC: a real gRPC client against the receiver on a free port. The same
recorded export as the OTLP/HTTP tests; the database is stubbed."""

import asyncio
import dataclasses
from datetime import datetime, timezone
from pathlib import Path

import grpc
import pytest
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from opentelemetry.proto.collector.trace.v1.trace_service_pb2_grpc import TraceServiceStub

from app import auth as auth_module
from app.config import settings
from app.otlp import grpc_server
from app.otlp import ingest as otlp_ingest

FIXTURES = Path(__file__).parent / "fixtures" / "otlp"
RECORDED_AT = datetime(2026, 10, 9, 15, 0, tzinfo=timezone.utc)


@pytest.fixture
def captured(monkeypatch):
    rows = []

    async def fake_insert(pool, batch):
        rows.extend(batch)

    async def nothing(pool, batch):
        pass

    async def any_service(principal, service):
        return True

    monkeypatch.setattr(otlp_ingest, "get_pool", object)
    monkeypatch.setattr(otlp_ingest, "writable_service", any_service)
    monkeypatch.setattr(otlp_ingest, "insert_events", fake_insert)
    monkeypatch.setattr(otlp_ingest, "record_deployments", nothing)
    monkeypatch.setattr(otlp_ingest, "_now", lambda: RECORDED_AT)
    grpc_server.limiter.reset()
    return rows


def _request() -> ExportTraceServiceRequest:
    message = ExportTraceServiceRequest()
    message.ParseFromString((FIXTURES / "express_http_protobuf.bin").read_bytes())
    return message


def _export(request, metadata, compression=None):
    async def run():
        server = await grpc_server.start(0)
        try:
            async with grpc.aio.insecure_channel(f"localhost:{server.reqly_port}", compression=compression) as channel:
                return await TraceServiceStub(channel).Export(request, metadata=metadata, timeout=10)
        finally:
            await server.stop(grace=None)

    return asyncio.run(run())


def test_export_stores_the_http_server_spans(captured):
    response = _export(_request(), [("x-reqly-key", settings.ingest_key)])
    assert response.partial_success.rejected_spans == 0
    assert len(captured) == 4  # as over OTLP/HTTP


def test_gzip_compressed_export(captured):
    response = _export(_request(), [("x-reqly-key", settings.ingest_key)], compression=grpc.Compression.Gzip)
    assert response.partial_success.rejected_spans == 0 and len(captured) == 4


def test_missing_or_wrong_key_is_unauthenticated(captured, monkeypatch):
    async def no_project_key(pool, key):
        return None

    monkeypatch.setattr("app.auth.get_pool", object)
    monkeypatch.setattr("app.auth.projects.lookup_key", no_project_key)
    for metadata in ([], [("x-reqly-key", "nope")]):
        with pytest.raises(grpc.aio.AioRpcError) as raised:
            _export(_request(), metadata)
        assert raised.value.code() == grpc.StatusCode.UNAUTHENTICATED
    assert captured == []


def test_a_valid_key_without_the_ingest_scope_is_denied(captured, monkeypatch):
    # the read key is a valid key while the dashboard is public
    monkeypatch.setattr(auth_module, "settings", dataclasses.replace(settings, public_dashboard=True))
    with pytest.raises(grpc.aio.AioRpcError) as raised:
        _export(_request(), [("x-reqly-key", settings.read_key)])
    assert raised.value.code() == grpc.StatusCode.PERMISSION_DENIED
    assert captured == []


def test_too_old_spans_come_back_as_partial_success(captured, monkeypatch):
    monkeypatch.setattr(otlp_ingest, "_now", lambda: datetime(2027, 1, 1, tzinfo=timezone.utc))
    response = _export(_request(), [("x-reqly-key", settings.ingest_key)])
    assert response.partial_success.rejected_spans == 4 and captured == []
    assert "older than" in response.partial_success.error_message


def test_rate_limited_per_ip(captured, monkeypatch):
    monkeypatch.setattr(grpc_server, "INGEST_IP_LIMIT", "1/minute")
    _export(_request(), [("x-reqly-key", settings.ingest_key)])
    with pytest.raises(grpc.aio.AioRpcError) as raised:
        _export(_request(), [("x-reqly-key", settings.ingest_key)])
    assert raised.value.code() == grpc.StatusCode.RESOURCE_EXHAUSTED


def test_peer_addresses():
    assert grpc_server.peer_ip("ipv4:10.0.0.7:51234") == "10.0.0.7"
    assert grpc_server.peer_ip("ipv6:[::1]:51234") == "::1"
    assert grpc_server.peer_ip("unix:/tmp/s") == "unix:/tmp/s"
