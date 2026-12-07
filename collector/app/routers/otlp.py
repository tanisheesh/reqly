"""OTLP/HTTP trace receiver: lets any OpenTelemetry-instrumented app report to
Reqly without a Reqly SDK.

Point an exporter at it with:
    OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=https://<collector>/otlp/v1/traces
    OTEL_EXPORTER_OTLP_HEADERS=x-reqly-key=<ingest key>
(or OTEL_EXPORTER_OTLP_ENDPOINT=https://<collector>/otlp -- exporters append
/v1/traces themselves). OTLP/gRPC is app/otlp/grpc_server.py. See https://reqly.tanisheesh.in/docs/instrument/opentelemetry/
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from google.protobuf.message import DecodeError
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
    ExportTraceServiceRequest,
    ExportTraceServiceResponse,
)

from .. import json_input
from ..auth import Principal, verify_ingest_key
from ..config import settings
from ..gzip_body import decompress
from ..otlp.ingest import MAX_BODY_BYTES, TooManySpans, store
from ..otlp.mapping import map_export_request, map_resource_spans
from ..otlp.spans import MalformedExport
from ..rate_limit import INGEST_IP_LIMIT, ingest_key, ingest_limit, limiter

router = APIRouter()

_PROTOBUF = "application/x-protobuf"
_JSON = "application/json"


def _respond(content_type: str, rejected: int, message: str) -> Response:
    if content_type == _PROTOBUF:
        response = ExportTraceServiceResponse()
        if rejected:
            response.partial_success.rejected_spans = rejected
            response.partial_success.error_message = message
        return Response(content=response.SerializeToString(), media_type=_PROTOBUF)
    body = {}
    if rejected:
        body = {"partialSuccess": {"rejectedSpans": str(rejected), "errorMessage": message}}
    return Response(content=json.dumps(body), media_type=_JSON)


@router.post("/otlp/v1/traces")
@limiter.limit(INGEST_IP_LIMIT)
@limiter.limit(ingest_limit, key_func=ingest_key)
async def export_traces(request: Request, principal: Principal = Depends(verify_ingest_key)) -> Response:
    content_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if content_type not in (_PROTOBUF, _JSON):
        raise HTTPException(
            status_code=415, detail=f"Content-Type must be {_PROTOBUF} or {_JSON}"
        )

    declared_length = request.headers.get("content-length")
    if declared_length and declared_length.isdigit() and int(declared_length) > MAX_BODY_BYTES:
        raise HTTPException(status_code=413, detail="request body too large")
    body = await request.body()
    if len(body) > MAX_BODY_BYTES:
        raise HTTPException(status_code=413, detail="request body too large")
    body = decompress(body, request.headers.get("content-encoding") or "")

    if content_type == _PROTOBUF:
        message = ExportTraceServiceRequest()
        try:
            message.ParseFromString(body)
        except DecodeError:
            raise HTTPException(status_code=400, detail="invalid protobuf body")
        result = map_export_request(message, settings.consumer_salt)
    else:
        try:
            payload = json_input.loads(body or b"{}")
        except UnicodeDecodeError:
            raise HTTPException(status_code=400, detail="invalid JSON body")
        except json_input.JSONInputError as exc:
            raise HTTPException(status_code=400, detail=f"invalid JSON body: {exc}")
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object")
        try:
            result = map_resource_spans(payload, settings.consumer_salt)
        except MalformedExport as exc:  # our own message, naming the OTLP field
            raise HTTPException(status_code=400, detail=f"invalid OTLP JSON: {exc}")

    try:
        await store(principal, result, "otlp")
    except TooManySpans as exc:
        raise HTTPException(status_code=413, detail=str(exc))
    return _respond(content_type, result.rejected, "; ".join(result.reasons))
