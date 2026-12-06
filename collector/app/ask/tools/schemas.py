"""The JSON schemas the model sees for each tool."""

from __future__ import annotations

from .common import BREAKDOWN_DIMENSIONS, GROUP_BY

_RANGE_PROPS = {
    "start": {"type": "string", "description": "ISO 8601 UTC start (inclusive). Default: end minus 24h."},
    "end": {"type": "string", "description": "ISO 8601 UTC end (exclusive). Default: now."},
}
_FILTER_PROPS = {
    "route": {"type": "string", "description": "Exact route template, e.g. /orders/{id}. Omit for all routes."},
    "environment": {"type": "string", "description": "Deployment environment, e.g. production. Omit for all."},
}


def _schema(name: str, description: str, properties: dict, required: list[str] | None = None) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": required or []},
        },
    }


TOOL_SCHEMAS = [
    _schema(
        "get_stats",
        "Request count, errors, error rate and p50/p95/p99 latency (ms) for a time range, "
        "optionally for one route, either as one total or grouped by route, hour or day.",
        {
            **_RANGE_PROPS,
            **_FILTER_PROPS,
            "group_by": {"type": "string", "enum": list(GROUP_BY), "description": "Default none (one total)."},
        },
    ),
    _schema(
        "compare_periods",
        "The same stats for two time ranges side by side, with the change -- e.g. before vs after a deploy, "
        "or yesterday vs the same hours a week earlier. With by_route, also lists the routes that changed most.",
        {
            "before_start": {"type": "string"}, "before_end": {"type": "string"},
            "after_start": {"type": "string"}, "after_end": {"type": "string"},
            **_FILTER_PROPS,
            "by_route": {"type": "boolean", "description": "Also compare route by route (only without route)."},
        },
        ["before_start", "before_end", "after_start", "after_end"],
    ),
    _schema(
        "get_breakdown",
        "Splits requests in a time range (last 14 days only) by one dimension -- host, environment, release, consumer_id, "
        "status_code, error_type or method -- with each value's share of traffic and of errors, error rate "
        "and p95. Use it to find what a problem is concentrated in.",
        {
            **_RANGE_PROPS,
            **_FILTER_PROPS,
            "dimension": {"type": "string", "enum": list(BREAKDOWN_DIMENSIONS)},
        },
        ["dimension"],
    ),
    _schema("list_releases", "Recent releases (deploys), newest first, with when each was first seen and its error rate and p95.", {}),
    _schema(
        "get_alerts",
        "Recent alerts: hourly anomalies (with baseline, z-score, release and root-cause hints), client error spikes (a 401/403/422/429 status taking a much larger share of a route's requests than usual), SLO burn alerts, and LLM cost spikes (with what drove the cost). Error and client error alerts include sample trace ids.",
        {"status": {"type": "string", "enum": ["open", "all"], "description": "Default all (recent, incl. resolved)."}},
    ),
    _schema("get_slos", "The service's SLOs with SLI, error budget remaining, burn rates and state.", {}),
    _schema(
        "get_consumers",
        "API consumers (hashed client ids sent by the SDK): the top ones by requests with error rates, or "
        "one consumer's routes when consumer_id is given.",
        {
            "window": {"type": "string", "enum": ["24h", "7d", "30d"], "description": "Default 7d."},
            "consumer_id": {"type": "string"},
        },
    ),
    _schema(
        "get_llm_costs",
        "LLM token usage and estimated cost (USD, list prices) per route and per day.",
        {"window": {"type": "string", "enum": ["24h", "7d", "30d"], "description": "Default 7d."}},
    ),
    _schema(
        "get_api_drift",
        "Compares the service's uploaded OpenAPI spec with the last 30 days of traffic: undocumented "
        "endpoints (called but not in the spec), dead ones (in the spec, never called) and deprecated "
        "endpoints still in use.",
        {},
    ),
]
