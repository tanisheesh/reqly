"""OTLP/gRPC trace receiver, on its own port (OTLP_GRPC_PORT; 4317 in the
Docker image, off when unset or 0). The same mapping, checks and storage as
OTLP/HTTP; the key goes in the `x-reqly-key` metadata:

    OTEL_EXPORTER_OTLP_PROTOCOL=grpc
    OTEL_EXPORTER_OTLP_ENDPOINT=http://<collector>:4317
    OTEL_EXPORTER_OTLP_HEADERS=x-reqly-key=<ingest key>

The server speaks plaintext gRPC: put TLS in front of it (a load balancer or
ingress with gRPC support) before it crosses a network you don't trust.
"""

from __future__ import annotations

import logging

import grpc
from fastapi import HTTPException
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
    ExportTraceServiceRequest,
    ExportTraceServiceResponse,
)
from opentelemetry.proto.collector.trace.v1.trace_service_pb2_grpc import (
    TraceServiceServicer,
    add_TraceServiceServicer_to_server,
)

from ..auth import verify_ingest_key
from ..config import settings
from ..rate_limit import INGEST_IP_LIMIT, ingest_bucket, ingest_limit, limiter
from .ingest import MAX_BODY_BYTES, TooManySpans, store
from .mapping import map_export_request

logger = logging.getLogger("reqly.collector")


def peer_ip(peer: str) -> str:
    """'ipv4:10.0.0.7:51234' / 'ipv6:[::1]:51234' -> the address."""
    kind, _, rest = peer.partition(":")
    if kind == "ipv4":
        return rest.rsplit(":", 1)[0]
    if kind == "ipv6":
        return rest.rsplit(":", 1)[0].strip("[]")
    return peer or "unknown"


class TraceService(TraceServiceServicer):
    async def Export(  # noqa: N802 (the OTLP service's method name)
        self, request: ExportTraceServiceRequest, context: grpc.aio.ServicerContext
    ) -> ExportTraceServiceResponse:
        metadata = {k: v for k, v in (context.invocation_metadata() or ()) if isinstance(v, str)}
        key = metadata.get("x-reqly-key") or ""
        ip = peer_ip(context.peer())
        bucket = ingest_bucket(key, ip)
        if not limiter.check(INGEST_IP_LIMIT, "otlp-grpc:ip", ip) or not limiter.check(
            ingest_limit(bucket), "otlp-grpc:key", bucket
        ):
            await context.abort(grpc.StatusCode.RESOURCE_EXHAUSTED, "rate limit exceeded")
        try:
            principal = await verify_ingest_key(key or None)
        except HTTPException as exc:
            # as over HTTP: an unknown key is unauthenticated, a valid one
            # without the ingest scope is denied
            if exc.status_code == 403:
                await context.abort(grpc.StatusCode.PERMISSION_DENIED, "this key can't ingest")
            await context.abort(grpc.StatusCode.UNAUTHENTICATED, "invalid or missing x-reqly-key metadata")
            return ExportTraceServiceResponse()  # not reached: abort() raises

        result = map_export_request(request, settings.consumer_salt)
        try:
            await store(principal, result, "otlp_grpc")
        except TooManySpans as exc:
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(exc))

        response = ExportTraceServiceResponse()
        if result.rejected:
            response.partial_success.rejected_spans = result.rejected
            response.partial_success.error_message = "; ".join(result.reasons)
        return response


async def start(port: int) -> grpc.aio.Server:
    """Starts the receiver on every interface; `port` 0 picks a free one
    (tests read it from `server.reqly_port`)."""
    server = grpc.aio.server(
        options=[
            # decompressed size: gzip bombs stop here too
            ("grpc.max_receive_message_length", MAX_BODY_BYTES),
            ("grpc.max_send_message_length", 64 * 1024),
        ]
    )
    add_TraceServiceServicer_to_server(TraceService(), server)
    try:
        bound = server.add_insecure_port(f"[::]:{port}")
    except RuntimeError:  # no IPv6 in this container
        bound = server.add_insecure_port(f"0.0.0.0:{port}")
    await server.start()
    server.reqly_port = bound  # type: ignore[attr-defined]
    logger.info("Reqly collector: OTLP/gRPC on port %s", bound)
    return server
