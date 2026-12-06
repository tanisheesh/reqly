"""The OpenAPI schema behind /docs and /openapi.json: tag groups, and the two
ways to authenticate (an `X-Reqly-Key` key, or a dashboard session as a
bearer token), declared per operation."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi

TAGS: list[dict[str, str]] = [
    {"name": "Ingest", "description": "SDKs, OTLP exporters, proxies and CI send events here with an ingest key."},
    {"name": "Metrics", "description": "Services, routes, releases and percentiles."},
    {"name": "Alerts", "description": "Open alerts and on-call actions: acknowledge, silence, mute."},
    {"name": "SLOs", "description": "Service level objectives and their error budgets."},
    {"name": "Insights", "description": "The weekly report."},
    {"name": "Ask", "description": "Ask Reqly: questions answered from read-only queries."},
    {"name": "API specs", "description": "Uploaded OpenAPI specs and drift against real traffic."},
    {"name": "Usage", "description": "Consumers and LLM usage per service."},
    {"name": "Projects", "description": "Projects, members and project keys (admin)."},
    {"name": "Auth", "description": "Dashboard sign-in: passwords, OIDC single sign-on and sessions."},
    {"name": "Health", "description": "Liveness and readiness, without a key."},
]

SECURITY_SCHEMES: dict[str, dict[str, str]] = {
    "ApiKeyAuth": {
        "type": "apiKey",
        "in": "header",
        "name": "X-Reqly-Key",
        "description": "The collector's ingest, read or admin key, or a project key with those scopes.",
    },
    "BearerAuth": {
        "type": "http",
        "scheme": "bearer",
        "description": "A dashboard session from POST /v1/auth/login or the OIDC sign-in.",
    },
}

_PUBLIC = {
    "/v1/health", "/v1/ready", "/v1/auth/config", "/v1/auth/login",
    "/v1/auth/oidc/start", "/v1/auth/oidc/callback", "/v1/auth/oidc/exchange",
}
_KEY_ONLY = {"/v1/ingest", "/v1/ingest/logs", "/otlp/v1/traces", "/v1/deployments"}
_SESSION_ONLY = {"/v1/auth/logout", "/v1/auth/me", "/v1/auth/password"}


def security_for(path: str) -> list[dict[str, list[str]]]:
    """Which credentials an operation takes; an empty list means none."""
    if path in _PUBLIC:
        return []
    if path in _KEY_ONLY:
        return [{"ApiKeyAuth": []}]
    if path in _SESSION_ONLY:
        return [{"BearerAuth": []}]
    return [{"ApiKeyAuth": []}, {"BearerAuth": []}]


def install(app: FastAPI) -> None:
    """Replaces app.openapi with one that adds the tags and security schemes."""

    def schema() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema
        spec = get_openapi(
            title=app.title,
            version=app.version,
            description=app.description,
            routes=app.routes,
            tags=TAGS,
            contact=app.contact,
            license_info=app.license_info,
        )
        spec.setdefault("components", {})["securitySchemes"] = SECURITY_SCHEMES
        for path, operations in spec["paths"].items():
            for operation in operations.values():
                operation["security"] = security_for(path)
        app.openapi_schema = spec
        return spec

    setattr(app, "openapi", schema)  # noqa: B010 -- mypy refuses assigning to a method
