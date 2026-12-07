"""Demo SLOs and a deliberately drifting OpenAPI spec, put on the collector at
every start of the load generator (both upserts, so restarts are harmless)."""

from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.request

logger = logging.getLogger("reqly.load_gen")

# Demo SLOs, created (or updated in place) on every start. flask-demo's
# /orders one is burning: release v2 broke it (see _REGRESSION_* in scenarios.py).
DEMO_SLOS = [
    {"service_name": "flask-demo", "name": "orders availability", "route": "/orders",
     "objective": "availability", "target": 0.99, "window_days": 28},
    {"service_name": "fastapi-demo", "name": "API availability", "route": None,
     "objective": "availability", "target": 0.98, "window_days": 28},
    {"service_name": "fastapi-demo", "name": "API latency", "route": None,
     "objective": "latency", "target": 0.95, "latency_threshold_ms": 1500, "window_days": 28},
]


def _put_json(url: str, key: str, body: dict) -> str | None:
    """PUTs `body`; why it failed ("HTTP 404", "connection refused"), else
    None. Never raises: the demo traffic matters more than the seed data."""
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "X-Reqly-Key": key},
        method="PUT",
    )
    try:
        with urllib.request.urlopen(req, timeout=10):
            return None
    except urllib.error.HTTPError as exc:
        return f"HTTP {exc.code}"
    except urllib.error.URLError as exc:  # refused, DNS, TLS
        return str(exc.reason)
    except OSError as exc:  # a timeout or reset while reading the answer
        return str(exc) or type(exc).__name__


def seed_slos(collector_url: str, key: str) -> None:
    for slo in DEMO_SLOS:
        if (failure := _put_json(f"{collector_url}/v1/slos", key, slo)) is not None:
            # Older collectors (< 0.5) have no SLO API; the demo works without it.
            logger.warning("could not create demo SLO %r: %s", slo["name"], failure)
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


def demo_openapi_spec(service_name: str, routes: list[tuple]) -> dict:
    paths: dict[str, dict] = {}
    operations = [(m, r) for r, m, *_ in routes if (m, r) not in _SPEC_UNDOCUMENTED] + _SPEC_DEAD
    for method, route in operations:
        path = route.replace("{id}", "{user_id}" if route.startswith("/users") else "{id}")
        op: dict = {"summary": f"{method} {route}", "responses": {"200": {"description": "OK"}}}
        names = re.findall(r"{([^}]+)}", path)
        if names:  # OpenAPI requires every path template to be declared
            op["parameters"] = [
                {"name": name, "in": "path", "required": True, "schema": {"type": "string"}} for name in names
            ]
        if (method, route) in _SPEC_DEPRECATED:
            op["deprecated"] = True
            op["summary"] = "List products (deprecated: use /catalog)"
        paths.setdefault(path, {})[method.lower()] = op
    return {"openapi": "3.1.0", "info": {"title": service_name, "version": "1.0.0"}, "paths": paths}


def seed_openapi(collector_url: str, key: str, services: list[str], routes: list[tuple]) -> None:
    for service_name in services:
        url = f"{collector_url}/v1/services/{service_name}/openapi"
        if (failure := _put_json(url, key, demo_openapi_spec(service_name, routes))) is not None:
            # Collectors before 0.7 have no spec upload; the demo works without it.
            logger.warning("could not upload demo OpenAPI spec: %s", failure)
            return
    logger.info("demo OpenAPI specs uploaded (%d)", len(services))
