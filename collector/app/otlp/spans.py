"""Reads both OTLP wire formats -- JSON from its camelCase dict, protobuf
straight from the parsed message, with no detour through a dict -- into the
same small span model, so there is a single mapping path."""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
from typing import Any

_SPAN_KIND_SERVER = {2, "2", "SPAN_KIND_SERVER"}
_STATUS_CODE_ERROR = {2, "2", "STATUS_CODE_ERROR"}


class MalformedExport(ValueError):
    """OTLP/JSON whose nesting isn't objects and lists of objects (a 400)."""


def _objects(value, what: str) -> list[dict]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise MalformedExport(f"{what} must be a list of objects")
    return value


def _object(value, what: str) -> dict:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise MalformedExport(f"{what} must be an object")
    return value


def _scalar(value, what: str):
    """A field OTLP/JSON sends as a string or a number (an enum, an id)."""
    if value is None or (isinstance(value, (str, int)) and not isinstance(value, bool)):
        return value
    raise MalformedExport(f"{what} must be a string or a number")


def _text(value, what: str) -> str | None:
    if value is None or isinstance(value, str):
        return value
    raise MalformedExport(f"{what} must be a string")


def _any_value(value):
    """Unwraps an OTLP AnyValue ({"stringValue": "x"} etc.)."""
    value = _object(value, "an attribute value")
    if not value:
        return None
    for key in ("stringValue", "boolValue", "doubleValue"):
        if key in value:
            return value[key]
    if "intValue" in value:  # int64 is a JSON string in OTLP/JSON
        try:
            return int(value["intValue"])
        except (TypeError, ValueError):
            return None
    return None


def _attributes(items) -> dict:
    return {
        _text(item.get("key"), "an attribute key"): _any_value(item.get("value"))
        for item in _objects(items, "attributes")
    }


@dataclass(slots=True)
class Span:
    is_server: bool
    trace_id: str  # lowercase hex
    span_id: str
    parent_id: str
    attrs: dict
    start_ns: Any  # int from protobuf; a string (or anything) from JSON
    end_ns: Any
    status_error: bool
    exception_type: Any  # exception.type of the first "exception" event


@dataclass(slots=True)
class Resource:
    attrs: dict
    spans: list[Span]


def _json_exception_type(span: dict):
    for event in _objects(span.get("events"), "events"):
        if event.get("name") == "exception":
            return _attributes(event.get("attributes")).get("exception.type")
    return None


def from_json(payload: dict) -> list[Resource]:
    resources = []
    for resource_spans in _objects(payload.get("resourceSpans"), "resourceSpans"):
        spans = [
            Span(
                is_server=_scalar(span.get("kind"), "kind") in _SPAN_KIND_SERVER,
                trace_id=hex_id(_text(span.get("traceId"), "traceId")),
                span_id=hex_id(_text(span.get("spanId"), "spanId")),
                parent_id=hex_id(_text(span.get("parentSpanId"), "parentSpanId")),
                attrs=_attributes(span.get("attributes")),
                start_ns=span.get("startTimeUnixNano"),
                end_ns=span.get("endTimeUnixNano"),
                status_error=_scalar(_object(span.get("status"), "status").get("code"), "status.code")
                in _STATUS_CODE_ERROR,
                exception_type=_json_exception_type(span),
            )
            for scope_spans in _objects(resource_spans.get("scopeSpans"), "scopeSpans")
            for span in _objects(scope_spans.get("spans"), "spans")
        ]
        attrs = _attributes(_object(resource_spans.get("resource"), "resource").get("attributes"))
        resources.append(Resource(attrs, spans))
    return resources


_PROTO_SCALARS = ("string_value", "bool_value", "int_value", "double_value")


def _proto_attributes(items) -> dict:
    out = {}
    for item in items:
        kind = item.value.WhichOneof("value")
        out[item.key] = getattr(item.value, kind) if kind in _PROTO_SCALARS else None
    return out


def _proto_exception_type(span):
    for event in span.events:
        if event.name == "exception":
            return _proto_attributes(event.attributes).get("exception.type")
    return None


def from_proto(message) -> list[Resource]:
    """message: a parsed ExportTraceServiceRequest."""
    resources = []
    for resource_spans in message.resource_spans:
        spans = [
            Span(
                is_server=span.kind == 2,  # SPAN_KIND_SERVER
                trace_id=span.trace_id.hex(),
                span_id=span.span_id.hex(),
                parent_id=span.parent_span_id.hex(),
                attrs=_proto_attributes(span.attributes),
                start_ns=span.start_time_unix_nano,
                end_ns=span.end_time_unix_nano,
                status_error=span.status.code == 2,  # STATUS_CODE_ERROR
                exception_type=_proto_exception_type(span),
            )
            for scope_spans in resource_spans.scope_spans
            for span in scope_spans.spans
        ]
        resources.append(Resource(_proto_attributes(resource_spans.resource.attributes), spans))
    return resources


def first(attrs: dict, *names: str):
    for name in names:
        value = attrs.get(name)
        if value not in (None, ""):
            return value
    return None


def hex_id(value: str | None) -> str:
    """OTLP/JSON encodes trace/span ids as hex; protobuf's own JSON printer
    (MessageToJson) produces base64. Normalize both to lowercase hex."""
    if not value:
        return ""
    # Hex trace/span ids are exactly 32/16 chars; their base64 forms are
    # 24/12 chars, so length disambiguates ids made only of hex characters.
    if len(value) in (32, 16):
        try:
            int(value, 16)
            return value.lower()
        except ValueError:
            pass  # not hex after all: try it as base64 below
    try:
        return base64.b64decode(value, validate=True).hex()
    except (binascii.Error, ValueError):
        return value
