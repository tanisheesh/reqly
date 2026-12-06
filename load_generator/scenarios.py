"""The demo's traffic shape and its deliberate incidents: a Monday login spike,
a bad deploy, a bad pod and prompt bloat. make_event() turns one simulated
request into a /v1/ingest event."""

from __future__ import annotations

import math
import random
import uuid
from datetime import datetime, timedelta, timezone

# API consumers, as the SDK would send them with consumer_header= and
# hash_consumer=False (readable tenant names instead of HMAC ids, for the
# demo). umbrella-partner is the integration still on the deprecated
# GET /products; health checks carry no consumer.
_CONSUMERS = [
    ("acme-mobile", 40), ("globex-web", 25), ("initech-batch", 12),
    ("hooli-ios", 10), ("stark-internal", 8), ("umbrella-partner", 5),
]
_DEPRECATED_CALLER = ("GET", "/products", "umbrella-partner", 0.7)

# LLM usage on /assistant/chat: most calls go to a small model, some to a
# bigger one. Priced by the collector's llm_prices.yaml.
_LLM_MODELS = [("gpt-4o-mini", 80), ("claude-haiku-4-5", 20)]

# Monday 08:00-09:00 degradation injected into /auth/login for interview demo.
# Only injected in the most recent 7 days: the detector compares this week
# against the same (day, hour) slot in earlier weeks, so a degradation that
# happens EVERY Monday is the seasonal baseline, not an anomaly.
_DEGRADE_ROUTE      = "/auth/login"
_DEGRADE_DOW        = 0   # Monday
_DEGRADE_HOUR       = 8
_DEGRADE_ERROR_RATE = 0.45  # strong enough to stand out at ~30 req/hour
_DEGRADE_P95_MS     = 1800.0
_DEGRADE_SINCE      = datetime.now(timezone.utc) - timedelta(days=7)

# Bad-deploy scenario for deploy-aware insights: flask-demo moved from v1 to
# v2 36 hours ago and v2 broke POST /orders. fastapi-demo ran one release the
# whole time. Releases are sent on every event, so the collector's
# deployments table and the dashboard's release markers pick them up.
_DEPLOY_AT = (datetime.now(timezone.utc) - timedelta(hours=36)).replace(
    minute=0, second=0, microsecond=0
)
_RELEASES: dict[str, list[tuple[str, datetime | None]]] = {
    "fastapi-demo": [("2026.10.0", None)],
    "flask-demo":   [("v1", None), ("v2", _DEPLOY_AT)],
}
_REGRESSION_SERVICE    = "flask-demo"
_REGRESSION_RELEASE    = "v2"
_REGRESSION_ENDPOINT   = ("POST", "/orders")
_REGRESSION_ERROR_RATE = 0.35
_REGRESSION_P95_FACTOR = 2.5

# Every service runs on three pods. Bad-pod scenario for root-cause hints:
# for two hours, ~29h ago, fastapi-demo's pod-3 times out on /products/{id}
# while the other pods stay healthy -- the weekly report's hints should say
# the errors came from pod-3 and are a new TimeoutError.
_PODS = 3
_BAD_POD_SERVICE = "fastapi-demo"
_BAD_POD_HOST    = "fastapi-demo-pod-3"
_BAD_POD_ROUTE   = "/products/{id}"
_BAD_POD_FROM    = (datetime.now(timezone.utc) - timedelta(hours=30)).replace(
    minute=0, second=0, microsecond=0
)
_BAD_POD_UNTIL   = _BAD_POD_FROM + timedelta(hours=2)
_BAD_POD_ERROR_RATE = 0.6
_BAD_POD_P95_FACTOR = 4.0

# Prompt-bloat scenario for LLM cost alerts: 6 hours ago fastapi-demo's
# /assistant/chat started sending ~6x the input tokens per call (think: the
# whole knowledge base pasted into the system prompt). The request rate is the
# same, so the hourly check reports a cost-per-request spike with "tokens per
# model call" as the driver. Backfilled hours are too quiet to clear the
# alert floor; live traffic does (docker-compose sets LLM_COST_ALERT_MIN_USD).
_PROMPT_BLOAT_SERVICE = "fastapi-demo"
_PROMPT_BLOAT_SINCE   = (datetime.now(timezone.utc) - timedelta(hours=6)).replace(
    minute=0, second=0, microsecond=0
)
_PROMPT_BLOAT_FACTOR  = 6


def _release_for(service_name: str, ts: datetime) -> str:
    current = _RELEASES[service_name][0][0]
    for release, live_from in _RELEASES[service_name]:
        if live_from is None or ts >= live_from:
            current = release
    return current


# Namespace for deterministic backfill event ids (any fixed UUID works).
BACKFILL_NAMESPACE = uuid.UUID("5d6f0f4e-6c2b-4f7e-9a51-2f4b3c8e1d07")


def _sample_duration_ms(p50: float, p95: float, rng: random.Random) -> float:
    """Log-normal approximation that reproduces the target percentiles."""
    sigma = (math.log(p95) - math.log(p50)) / 1.645
    return max(1.0, rng.lognormvariate(math.log(p50), sigma))


def make_event(
    service_name: str,
    route: str,
    method: str,
    p50_ms: float,
    p95_ms: float,
    error_rate: float,
    ts: datetime,
    rng: random.Random | None = None,
    event_id: str | None = None,
) -> dict:
    if (
        route == _DEGRADE_ROUTE
        and ts >= _DEGRADE_SINCE
        and ts.weekday() == _DEGRADE_DOW
        and ts.hour == _DEGRADE_HOUR
    ):
        error_rate = _DEGRADE_ERROR_RATE
        p95_ms     = _DEGRADE_P95_MS

    release = _release_for(service_name, ts)
    if (
        service_name == _REGRESSION_SERVICE
        and release == _REGRESSION_RELEASE
        and (method, route) == _REGRESSION_ENDPOINT
    ):
        error_rate = max(error_rate, _REGRESSION_ERROR_RATE)
        p95_ms     = p95_ms * _REGRESSION_P95_FACTOR

    rng = rng or random  # the random module exposes the same methods as a Random
    host = f"{service_name}-pod-{rng.randint(1, _PODS)}"
    error_type = "InternalServerError"
    if (
        service_name == _BAD_POD_SERVICE
        and host == _BAD_POD_HOST
        and route == _BAD_POD_ROUTE
        and _BAD_POD_FROM <= ts < _BAD_POD_UNTIL
    ):
        error_rate = max(error_rate, _BAD_POD_ERROR_RATE)
        p95_ms     = p95_ms * _BAD_POD_P95_FACTOR
        error_type = "TimeoutError"

    is_error    = rng.random() < error_rate
    duration_ms = _sample_duration_ms(p50_ms, p95_ms, rng)
    status_code = (
        rng.choice([500, 502, 503]) if is_error
        else rng.choices([200, 201, 204], weights=[8, 1, 1])[0]
    )
    extra = {"consumer_id": _consumer_for(method, route, rng)}
    if route == "/assistant/chat" and not is_error:
        extra.update(_llm_usage(rng))
        if service_name == _PROMPT_BLOAT_SERVICE and ts >= _PROMPT_BLOAT_SINCE:
            extra["llm_input_tokens"] *= _PROMPT_BLOAT_FACTOR
    return {
        **extra,
        "event_id":    event_id or str(uuid.uuid4()),
        "timestamp":   ts.isoformat(),
        "method":      method,
        "route":       route,
        "status_code": status_code,
        "duration_ms": round(duration_ms, 2),
        "error":       is_error,
        "error_type":  error_type if is_error else None,
        "host":        host,
        "release":     release,
    }


def _consumer_for(method: str, route: str, rng) -> str | None:
    if route == "/health":
        return None
    dep_method, dep_route, caller, share = _DEPRECATED_CALLER
    if (method, route) == (dep_method, dep_route) and rng.random() < share:
        return caller
    if rng.random() < 0.1:  # anonymous traffic
        return None
    names, weights = zip(*_CONSUMERS)
    return rng.choices(names, weights=weights)[0]


def _llm_usage(rng) -> dict:
    models, weights = zip(*_LLM_MODELS)
    return {
        "llm_model": rng.choices(models, weights=weights)[0],
        "llm_input_tokens": max(50, int(rng.gauss(1400, 350))),
        "llm_output_tokens": max(10, int(rng.gauss(260, 90))),
    }
