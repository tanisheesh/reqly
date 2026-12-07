"""Context around the numbers: releases, alerts, SLOs, API drift, consumers, LLM costs."""

from __future__ import annotations

import json
from datetime import datetime

from ...consumers import queries as consumer_queries
from ...db import queries
from ...llm.usage import llm_usage
from ...openapi import store as openapi_store
from ...slo import status as slo_status
from .common import MAX_GROUPS, ToolError, num, ts


async def list_releases(pool, service: str, args: dict, now: datetime) -> dict:
    releases = await queries.list_releases(pool, service, limit=10)
    return {
        "releases": [
            {
                "release": r["release"],
                "first_seen": ts(r["first_seen_at"]),
                "last_seen": ts(r["last_seen_at"]),
                "environments": r["environments"],
                "requests_last_14d": r["request_count"],
                "error_rate": num(r["error_rate"]),
                "p95_ms": num(r["p95_ms"]),
            }
            for r in releases
        ]
    }


async def get_alerts(pool, service: str, args: dict, now: datetime) -> dict:
    status = args.get("status") or "all"
    if status not in ("open", "all"):
        raise ToolError("status must be open or all")
    rows = await pool.fetch(
        """
        SELECT kind, route, opened_at, last_hour, resolved_at, details
        FROM alerts
        WHERE service_name = $1 AND ($2 = 'all' OR resolved_at IS NULL)
        ORDER BY opened_at DESC
        LIMIT 15
        """,
        service, status,
    )
    alerts = []
    for r in rows:
        details = r["details"]
        if isinstance(details, str):
            details = json.loads(details)
        alert = {
            "kind": r["kind"],
            "route": r["route"],
            "opened": ts(r["opened_at"]),
            "resolved": ts(r["resolved_at"]) if r["resolved_at"] else None,
        }
        if r["kind"] == "slo":
            st = details.get("status", {})
            alert["slo"] = details.get("slo", {}).get("name")
            alert["state"] = st.get("state")
            alert["burn_rate_1h"] = st.get("burn_rates", {}).get("1h")
        elif r["kind"] == "llm_cost":
            alert["hour"] = ts(r["last_hour"]) if r["last_hour"] else None
            alert["cause"] = details.get("cause")
            for key in ("observed_cost_usd", "baseline_cost_usd", "extra_cost_usd",
                        "observed_cost_per_1k_requests", "baseline_cost_per_1k_requests"):
                alert[key] = num(details.get(key))
            alert["drivers"] = [d.get("text") for d in details.get("drivers") or []]
            if details.get("model_mix"):
                alert["model_mix"] = details["model_mix"].get("text")
        elif r["kind"] == "client_errors":
            alert["hour"] = ts(r["last_hour"]) if r["last_hour"] else None
            alert["status_code"] = details.get("status_code")
            for key in ("observed_share", "baseline_share", "observed_count", "requests", "z_score"):
                alert[key] = num(details.get(key))
            alert["also"] = [
                {"status_code": x.get("status_code"), "observed_share": num(x.get("observed_share"))}
                for x in details.get("statuses") or [] if x.get("status_code") != details.get("status_code")
            ]
            ctx = details.get("release_context") or {}
            if ctx.get("is_new_release"):
                alert["new_release"] = ctx.get("release")
            if details.get("trace_ids"):
                alert["trace_ids"] = details["trace_ids"][:3]
        else:
            for key in ("observed_error_rate", "baseline_error_rate", "observed_p95_ms",
                        "baseline_p95_ms", "z_score"):
                alert[key] = num(details.get(key))
            alert["hour"] = ts(r["last_hour"]) if r["last_hour"] else None
            ctx = details.get("release_context") or {}
            if ctx.get("is_new_release"):
                alert["new_release"] = ctx.get("release")
            alert["hints"] = [h.get("text") for h in details.get("hints") or []]
            if details.get("trace_ids"):
                alert["trace_ids"] = details["trace_ids"][:3]
        alerts.append(alert)
    return {"status": status, "alerts": alerts}


async def get_slos(pool, service: str, args: dict, now: datetime) -> dict:
    slos = []
    for slo in await slo_status.list_slos(pool, service):
        st = await slo_status.slo_status(pool, slo, now)
        slos.append({
            "name": slo["name"],
            "route": slo["route"] or "all routes",
            "objective": slo["objective"],
            "target": slo["target"],
            "latency_threshold_ms": slo["latency_threshold_ms"],
            "window_days": slo["window_days"],
            "state": st["state"],
            "sli": num(st["sli"], 6),
            "budget_remaining": num(st["budget_remaining"]),
            "burn_rates": {k: num(v) for k, v in st["burn_rates"].items()},
        })
    return {"slos": slos}


MAX_DRIFT_ITEMS = 10


async def get_api_drift(pool, service: str, args: dict, now: datetime) -> dict:
    report = await openapi_store.drift_report(pool, service, now)
    if report is None:
        return {"spec": None, "note": "no OpenAPI spec has been uploaded for this service"}

    def trim(items, keys):
        return [{k: ts(v) if isinstance(v, datetime) else v for k, v in item.items() if k in keys}
                for item in items[:MAX_DRIFT_ITEMS]]

    return {
        "spec": {"title": report["spec"]["title"], "version": report["spec"]["version"],
                 "uploaded": ts(report["spec"]["uploaded_at"])},
        "window_days": report["window_days"],
        "operations_in_spec": report["operations"],
        "operations_with_traffic": report["documented_in_use"],
        "coverage": num(report["coverage"]),
        "undocumented_share_of_requests": num(report["undocumented_requests"] / report["total_requests"])
        if report["total_requests"] else None,
        "unmatched_404_requests": report["unmatched_requests"],
        "undocumented": trim(report["undocumented"], {"method", "route", "requests", "error_rate", "last_seen"}),
        "undocumented_count": len(report["undocumented"]),
        "dead": trim(report["dead"], {"method", "path", "operation_id", "deprecated"}),
        "dead_count": len(report["dead"]),
        "deprecated_in_use": [
            {**item, "consumers": [c["consumer_id"] for c in op.get("consumers", [])]}
            for item, op in zip(
                trim(report["deprecated_in_use"], {"method", "path", "requests", "last_seen"}),
                report["deprecated_in_use"],
            )
        ],
    }


USAGE_WINDOWS = ("24h", "7d", "30d")


def window_arg(args: dict) -> str:
    window = args.get("window")
    if window is None:
        return "7d"
    if window not in USAGE_WINDOWS:
        raise ToolError(f"window must be one of {', '.join(USAGE_WINDOWS)}")
    return window


async def get_consumers(pool, service: str, args: dict, now: datetime) -> dict:
    window = window_arg(args)
    consumer_id = args.get("consumer_id")
    if consumer_id:
        detail = await consumer_queries.consumer_detail(pool, service, consumer_id, window, now)
        if detail is None:
            return {"consumer_id": consumer_id, "note": "no traffic from this consumer in the window"}
        return {
            "consumer_id": consumer_id,
            "window": window,
            "routes": [
                {"method": r["method"], "route": r["route"], "requests": r["requests"],
                 "error_rate": num(r["error_rate"]), "p95_ms": num(r["p95_ms"])}
                for r in detail["routes"][:MAX_GROUPS]
            ],
        }
    top = await consumer_queries.top_consumers(pool, service, window, now)
    if not top["requests_with_consumer"]:
        return {"window": window, "note": "no request in the window carried a consumer id "
                "(the SDK's consumer_header / consumer option isn't set)"}
    return {
        "window": window,
        "consumers": top["consumers"],
        "share_of_requests_with_consumer": num(top["requests_with_consumer"] / top["requests"]),
        "top": [
            {"consumer_id": c["consumer_id"], "requests": c["requests"],
             "share_of_requests": num(c["share_of_requests"]), "errors": c["errors"],
             "error_rate": num(c["error_rate"]), "routes": c["routes"]}
            for c in top["top"][:15]
        ],
    }


async def get_llm_costs(pool, service: str, args: dict, now: datetime) -> dict:
    window = window_arg(args)
    usage = await llm_usage(pool, service, window, now)
    if not usage["totals"]["llm_requests"]:
        return {"window": window, "note": "no LLM usage recorded (reqly.record_llm_usage)"}
    return {
        "window": window,
        "prices_as_of": usage["prices_as_of"],
        "total_cost_usd": num(usage["totals"]["cost_usd"]),
        "llm_requests": usage["totals"]["llm_requests"],
        "input_tokens": usage["totals"]["input_tokens"],
        "output_tokens": usage["totals"]["output_tokens"],
        "routes": [
            {"route": r["route"], "cost_usd": num(r["cost_usd"]),
             "cost_per_1k_requests": num(r["cost_per_1k_requests"]),
             "tokens_per_llm_request": num(r["tokens_per_llm_request"]),
             "models": [m["model"] for m in r["models"]]}
            for r in usage["routes"][:MAX_GROUPS]
        ],
        "daily_cost_usd": [{"day": ts(d["day"])[:10], "cost_usd": num(d["cost_usd"])} for d in usage["daily"]],
        "unpriced_models": [m["model"] for m in usage["unpriced_models"]],
    }
