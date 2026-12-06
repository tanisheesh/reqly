#!/usr/bin/env python3
"""Synthetic load generator for the Reqly demo.

Startup sequence:
  1. Wait until the collector's /v1/health returns 200.
  2. Backfill BACKFILL_WEEKS of historical data at BACKFILL_EVENTS_PER_HOUR
     events per route per hour — gives the AI Insights pipeline enough seasonal
     data to detect the Monday-morning /auth/login degradation scenario.
  3. Loop forever generating live traffic at LIVE_RPS requests per second.

Two synthetic services are instrumented: fastapi-demo and flask-demo.
"""
from __future__ import annotations

import json
import logging
import math
import os
import random
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("reqly.load_gen")

COLLECTOR_URL          = os.environ.get("REQLY_COLLECTOR_URL", "http://collector:8000")
INGEST_KEY             = os.environ.get("REQLY_INGEST_KEY", "demo-key")
BACKFILL_WEEKS         = int(os.environ.get("BACKFILL_WEEKS", "8"))
BACKFILL_EVENTS_PER_HOUR = int(os.environ.get("BACKFILL_EVENTS_PER_HOUR", "30"))
LIVE_RPS               = float(os.environ.get("LIVE_RPS", "2"))
BATCH_SIZE             = 500
_MAX_POST_ATTEMPTS     = 8

SERVICES = ["fastapi-demo", "flask-demo"]

# (route, method, p50_ms, p95_ms, baseline_error_rate)
ROUTES: list[tuple[str, str, float, float, float]] = [
    ("/users/{id}",    "GET",  80,   750,  0.010),
    ("/users",         "GET",  55,   380,  0.005),
    ("/users",         "POST", 130,  950,  0.020),
    ("/products/{id}", "GET",  50,   320,  0.008),
    ("/products",      "GET",  65,   480,  0.005),
    ("/auth/login",    "POST", 210,  1100, 0.030),
    ("/auth/logout",   "POST", 35,   180,  0.001),
    ("/orders/{id}",   "GET",  160,  1050, 0.015),
    ("/orders",        "POST", 290,  1900, 0.025),
    ("/health",        "GET",  4,    18,   0.000),
    ("/assistant/chat", "POST", 620,  1600, 0.010),  # calls an LLM (see _llm_usage)
]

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
_BACKFILL_NAMESPACE = uuid.UUID("5d6f0f4e-6c2b-4f7e-9a51-2f4b3c8e1d07")


def _sample_duration_ms(p50: float, p95: float, rng: random.Random) -> float:
    """Log-normal approximation that reproduces the target percentiles."""
    sigma = (math.log(p95) - math.log(p50)) / 1.645
    return max(1.0, rng.lognormvariate(math.log(p50), sigma))


def _make_event(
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


def _post_batch(service_name: str, events: list[dict], backfill: bool = False) -> bool:
    payload = json.dumps({
        "service_name": service_name,
        "sdk_version":  "0.1.3",
        # History older than the raw retention window is only accepted as an
        # explicit backfill; the generator always sends complete hours.
        "backfill":     backfill,
        "events":       events,
    }).encode()
    req = urllib.request.Request(
        f"{COLLECTOR_URL}/v1/ingest",
        data=payload,
        headers={"Content-Type": "application/json", "X-Reqly-Key": INGEST_KEY},
        method="POST",
    )
    # The backfill sends batches faster than the collector's per-IP rate
    # limit allows, so 429 (and transient 5xx / connection errors) are
    # retried with backoff instead of silently dropping weeks of history.
    for attempt in range(_MAX_POST_ATTEMPTS):
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status < 400
        except urllib.error.HTTPError as exc:
            if exc.code != 429 and exc.code < 500:
                logger.warning("ingest rejected with %s, dropping batch", exc.code)
                return False
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            delay = float(retry_after) if retry_after and retry_after.isdigit() else 2 ** attempt
        except Exception as exc:
            logger.warning("ingest failed (%s), retrying", exc)
            delay = 2 ** attempt
        time.sleep(min(delay, 30))
    logger.warning("ingest failed after %d attempts, dropping batch", _MAX_POST_ATTEMPTS)
    return False


def wait_for_collector() -> None:
    for attempt in range(1, 61):
        try:
            with urllib.request.urlopen(f"{COLLECTOR_URL}/v1/health", timeout=5) as resp:
                if resp.status == 200:
                    logger.info("collector is ready")
                    return
        except Exception:
            pass  # not up yet: retry below
        logger.info("waiting for collector (%d/60)…", attempt)
        time.sleep(2)
    raise RuntimeError("collector never became healthy after 120 s")


def backfill() -> None:
    """Deterministic per (service, hour): a fixed seed and uuid5 event ids
    mean a re-run (container restart, `docker compose up` again) regenerates
    byte-identical events for every hour it overlaps, and the collector's
    ON CONFLICT (time, event_id) DO NOTHING drops them instead of
    duplicating history."""
    now   = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    start = now - timedelta(weeks=BACKFILL_WEEKS)
    total_hours = int((now - start).total_seconds() // 3600)
    logger.info(
        "backfilling %d weeks (%d hours) × %d events/route/hour for %d services…",
        BACKFILL_WEEKS, total_hours, BACKFILL_EVENTS_PER_HOUR, len(SERVICES),
    )

    for service_name in SERVICES:
        batch: list[dict] = []
        shipped = 0

        for hour_offset in range(total_hours):
            hour_start = start + timedelta(hours=hour_offset)
            hour_key = f"{service_name}|{hour_start.isoformat()}"
            rng = random.Random(hour_key)
            for route, method, p50, p95, err_rate in ROUTES:
                for i in range(BACKFILL_EVENTS_PER_HOUR):
                    ts = hour_start + timedelta(seconds=rng.randint(0, 3599))
                    event_id = str(uuid.uuid5(_BACKFILL_NAMESPACE, f"{hour_key}|{method} {route}|{i}"))
                    batch.append(
                        _make_event(service_name, route, method, p50, p95, err_rate, ts, rng, event_id)
                    )
                    if len(batch) >= BATCH_SIZE:
                        _post_batch(service_name, batch, backfill=True)
                        shipped += len(batch)
                        batch = []

        if batch:
            _post_batch(service_name, batch, backfill=True)
            shipped += len(batch)

        logger.info("backfill done for %s — %d events sent", service_name, shipped)

    logger.info("backfill complete")


def live_loop() -> None:
    logger.info("starting live traffic at %.1f req/s across %d services", LIVE_RPS, len(SERVICES))
    sleep_s = 1.0 / LIVE_RPS
    while True:
        service_name            = random.choice(SERVICES)
        route, method, p50, p95, err_rate = random.choice(ROUTES)
        now = datetime.now(timezone.utc)
        event = _make_event(service_name, route, method, p50, p95, err_rate, now)
        _post_batch(service_name, [event])
        time.sleep(sleep_s)


# Demo SLOs, created (or updated in place) on every start. flask-demo's
# /orders one is burning: release v2 broke it (see _REGRESSION_*).
DEMO_SLOS = [
    {"service_name": "flask-demo", "name": "orders availability", "route": "/orders",
     "objective": "availability", "target": 0.99, "window_days": 28},
    {"service_name": "fastapi-demo", "name": "API availability", "route": None,
     "objective": "availability", "target": 0.98, "window_days": 28},
    {"service_name": "fastapi-demo", "name": "API latency", "route": None,
     "objective": "latency", "target": 0.95, "latency_threshold_ms": 1500, "window_days": 28},
]


def seed_slos() -> None:
    for slo in DEMO_SLOS:
        req = urllib.request.Request(
            f"{COLLECTOR_URL}/v1/slos",
            data=json.dumps(slo).encode(),
            headers={"Content-Type": "application/json", "X-Reqly-Key": INGEST_KEY},
            method="PUT",
        )
        try:
            with urllib.request.urlopen(req, timeout=10):
                pass
        except urllib.error.HTTPError as exc:
            # Older collectors (< 0.5) have no SLO API; the demo works without it.
            logger.warning("could not create demo SLO %r: HTTP %s", slo["name"], exc.code)
            return
    logger.info("demo SLOs ready (%d)", len(DEMO_SLOS))


# Demo OpenAPI spec, uploaded for every demo service on start. It drifts
# from the traffic on purpose: POST /auth/logout is called but missing
# (undocumented), GET /products is deprecated but still called, and two
# operations are never called (dead). Parameter names differ from the
# routes ({user_id} vs {id}) -- drift matching compares path shapes.
_SPEC_UNDOCUMENTED = {("POST", "/auth/logout")}
_SPEC_DEPRECATED = {("GET", "/products")}
_SPEC_DEAD = [("DELETE", "/users/{user_id}"), ("GET", "/reports/legacy")]


def demo_openapi_spec(service_name: str) -> dict:
    paths: dict[str, dict] = {}
    operations = [(m, r) for r, m, *_ in ROUTES if (m, r) not in _SPEC_UNDOCUMENTED] + _SPEC_DEAD
    for method, route in operations:
        path = route.replace("{id}", "{user_id}" if route.startswith("/users") else "{id}")
        op = {"summary": f"{method} {route}", "responses": {"200": {"description": "OK"}}}
        if (method, route) in _SPEC_DEPRECATED:
            op["deprecated"] = True
            op["summary"] = "List products (deprecated: use /catalog)"
        paths.setdefault(path, {})[method.lower()] = op
    return {"openapi": "3.1.0", "info": {"title": service_name, "version": "1.0.0"}, "paths": paths}


def seed_openapi() -> None:
    for service_name in SERVICES:
        req = urllib.request.Request(
            f"{COLLECTOR_URL}/v1/services/{service_name}/openapi",
            data=json.dumps(demo_openapi_spec(service_name)).encode(),
            headers={"Content-Type": "application/json", "X-Reqly-Key": INGEST_KEY},
            method="PUT",
        )
        try:
            with urllib.request.urlopen(req, timeout=10):
                pass
        except urllib.error.HTTPError as exc:
            # Collectors before 0.7 have no spec upload; the demo works without it.
            logger.warning("could not upload demo OpenAPI spec: HTTP %s", exc.code)
            return
    logger.info("demo OpenAPI specs uploaded (%d)", len(SERVICES))


if __name__ == "__main__":
    wait_for_collector()
    seed_slos()
    seed_openapi()
    backfill()
    live_loop()
