"""Maps OTLP trace payloads to Reqly request_events rows.

Reqly is API-level, not a tracing backend: only SERVER spans that describe
an HTTP request become events. Client/internal/producer/consumer spans and
non-HTTP server spans (gRPC, messaging) are skipped by design.

LLM usage from GenAI spans is summed onto its request (genai.py); both wire
formats arrive as the same span model (spans.py). Handles both the stable HTTP semantic conventions
(http.request.method, http.response.status_code) and the legacy names
(http.method, http.status_code) still emitted by older instrumentations.
"""

from __future__ import annotations

import hashlib
import hmac
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

from ..db.queries import event_row
from ..llm.splits import split_rows
from ..traces import keep_trace_id, normalize_trace_id
from .genai import MAX_SHORT_TEXT_LEN, llm_usage_by_server_span
from .spans import Resource, Span, first, from_json, from_proto

# Namespace for event ids derived from (traceId, spanId): exporters retry
# failed exports, and a deterministic id lets the existing ON CONFLICT dedup
# drop the duplicates.
_SPAN_NAMESPACE = uuid.UUID("0b9a3c1e-7f4d-4e2a-9c6b-5d8e1f2a3b4c")


UNMATCHED_ROUTE = "__unmatched__"

# Limits mirror the /v1/ingest validation (routers/ingest.py).
_MAX_SERVICE_NAME_LEN = 128
_MAX_ROUTE_LEN = 512
_MAX_METHOD_LEN = 16
_MAX_RELEASE_LEN = 128
_MAX_ENVIRONMENT_LEN = 32
_MAX_DURATION_MS = 300_000


@dataclass
class MappingResult:
    rows: list[tuple] = field(default_factory=list)
    skipped: int = 0  # not HTTP server spans -- ignored by design, not an error
    rejected: int = 0  # HTTP server spans that failed validation
    reasons: list[str] = field(default_factory=list)
    # llm_usage_splits rows for requests whose spans called several models
    llm_splits: list[tuple] = field(default_factory=list)

    def reject(self, reason: str) -> None:
        self.rejected += 1
        if len(self.reasons) < 5:  # keep the error message short
            self.reasons.append(reason)


def _nanos_to_datetime(nanos: int) -> datetime:
    return datetime.fromtimestamp(nanos / 1e9, tz=timezone.utc)


def _truncate(value, limit: int) -> str | None:
    if value in (None, ""):
        return None
    return str(value)[:limit]


def map_resource_spans(payload: dict, consumer_salt: str | None = None) -> MappingResult:
    """payload: an ExportTraceServiceRequest in OTLP/JSON shape."""
    return _map(from_json(payload), consumer_salt)


def map_export_request(message, consumer_salt: str | None = None) -> MappingResult:
    """message: a parsed protobuf ExportTraceServiceRequest."""
    return _map(from_proto(message), consumer_salt)


def _map(resources: list[Resource], consumer_salt: str | None) -> MappingResult:
    result = MappingResult()
    llm_usage = llm_usage_by_server_span(resources)
    for item in resources:
        resource = item.attrs
        service_name = _truncate(
            resource.get("service.name") or "unknown_service", _MAX_SERVICE_NAME_LEN
        )
        release = _truncate(resource.get("service.version"), _MAX_RELEASE_LEN)
        environment = _truncate(
            first(resource, "deployment.environment.name", "deployment.environment"),
            _MAX_ENVIRONMENT_LEN,
        )
        host = _truncate(
            first(resource, "k8s.pod.name", "host.name", "service.instance.id"),
            MAX_SHORT_TEXT_LEN,
        )

        for span in item.spans:
            _map_span(span, service_name, release, environment, host, result, llm_usage, consumer_salt)
    return result


def consumer_hash(value, salt: str) -> str:
    """The SDKs' consumer id: HMAC-SHA256 with the salt, first 16 hex digits,
    so one caller gets the same id whether it reaches Reqly via an SDK or OTLP."""
    return hmac.new(salt.encode(), str(value).encode(), hashlib.sha256).hexdigest()[:16]


def _consumer_id(attrs: dict, salt: str | None) -> str | None:
    """reqly.consumer_id or enduser.id, hashed. OTLP exporters send them in
    plain text, and a raw user id or email must never be stored: without
    REQLY_CONSUMER_SALT the consumer is dropped instead."""
    value = first(attrs, "reqly.consumer_id", "enduser.id")
    if value is None or not salt:
        return None
    return consumer_hash(value, salt)


def _map_span(span: Span, service_name, release, environment, host, result: MappingResult, llm_usage=None,
              consumer_salt: str | None = None) -> None:
    if not span.is_server:
        result.skipped += 1
        return

    attrs = span.attrs
    method = first(attrs, "http.request.method", "http.method")
    status_code = first(attrs, "http.response.status_code", "http.status_code")
    if method is None and status_code is None:
        result.skipped += 1  # a server span, but not HTTP (gRPC, messaging, ...)
        return

    span_id = f"{span.trace_id}:{span.span_id}"
    if method is None:
        result.reject(f"span {span_id}: missing http.request.method")
        return
    try:
        status_code = int(status_code) if status_code is not None else None
    except (TypeError, ValueError):
        status_code = None

    try:
        start_ns = int(span.start_ns or 0)
        end_ns = int(span.end_ns or 0)
    except (TypeError, ValueError):
        result.reject(f"span {span_id}: invalid timestamps")
        return
    if not start_ns or not end_ns:
        result.reject(f"span {span_id}: missing timestamps")
        return
    duration_ms = (end_ns - start_ns) / 1e6
    if duration_ms < 0 or duration_ms > _MAX_DURATION_MS:
        result.reject(f"span {span_id}: duration out of range")
        return

    span_status_error = span.status_error
    if status_code is None:
        # No response was sent (connection dropped, unhandled crash before
        # headers). Count it the way the Python SDK does: as a 500.
        status_code = 500 if span_status_error else None
    if status_code is None or not 100 <= status_code <= 599:
        result.reject(f"span {span_id}: missing or invalid http.response.status_code")
        return

    error = status_code >= 500 or span_status_error
    error_type = attrs.get("error.type")
    if error_type is None:
        error_type = span.exception_type
    if error_type is not None and str(error_type).isdigit():
        error_type = None  # semconv sets error.type to the status code for HTTP errors

    route = _truncate(attrs.get("http.route"), _MAX_ROUTE_LEN) or UNMATCHED_ROUTE
    # The Express instrumentation reports http.route "/" for requests no
    # route matched (it comes from the always-on expressInit middleware), so
    # 404 scans would all pile onto "/". A static "/" route can only have
    # matched the path "/" itself, so any other path means nothing matched.
    if route == "/":
        path = first(attrs, "url.path", "http.target")
        if path is not None and str(path).split("?", 1)[0] not in ("/", ""):
            route = UNMATCHED_ROUTE

    event_id = str(uuid.uuid5(_SPAN_NAMESPACE, span_id))
    event_time = _nanos_to_datetime(end_ns)
    llm = dict((llm_usage or {}).get((span.trace_id, span.span_id), {}))
    per_model = llm.pop("per_model", [])
    result.llm_splits += split_rows(event_id, event_time, service_name, route, per_model)
    result.rows.append(
        event_row(
            event_id=event_id,
            time=event_time,
            service_name=service_name,
            method=str(method).upper()[:_MAX_METHOD_LEN],
            route=route,
            status_code=status_code,
            duration_ms=duration_ms,
            is_error=error,
            error_type=_truncate(error_type, MAX_SHORT_TEXT_LEN),
            host=host,
            release=release,
            environment=environment,
            request_bytes=_byte_count(attrs, "http.request.body.size", "http.request_content_length"),
            response_bytes=_byte_count(attrs, "http.response.body.size", "http.response_content_length"),
            consumer_id=_consumer_id(attrs, consumer_salt),
            trace_id=keep_trace_id(normalize_trace_id(span.trace_id), status_code, duration_ms),
            **llm,
        )
    )


def _byte_count(attrs: dict, *names: str) -> int | None:
    value = first(attrs, *names)
    try:
        value = int(value)
    except (TypeError, ValueError):
        return None
    return value if 0 <= value <= 10 * 1024**3 else None
