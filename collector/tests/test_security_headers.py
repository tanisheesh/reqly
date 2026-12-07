"""Baseline security headers on every response; the strict CSP only on dashboard pages."""

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.main import app
from app.security_headers import BASELINE, SecurityHeadersMiddleware

EXPECTED = {name.decode(): value.decode() for name, value in BASELINE}


def test_every_api_response_carries_the_baseline():
    client = TestClient(app)
    for res in (client.get("/v1/health"), client.get("/v1/no-such-route"), client.get("/openapi.json")):
        for name, value in EXPECTED.items():
            assert res.headers[name] == value, (res.request.url, name)


def test_the_api_docs_keep_working_without_a_csp():
    res = TestClient(app).get("/docs")
    assert res.status_code == 200
    assert "content-security-policy" not in res.headers  # Swagger UI loads from a CDN


def test_a_handler_can_override_a_baseline_header():
    inner = FastAPI()

    @inner.get("/embed")
    async def embed():
        return JSONResponse({}, headers={"X-Frame-Options": "SAMEORIGIN"})

    res = TestClient(SecurityHeadersMiddleware(inner)).get("/embed")
    assert res.headers["x-frame-options"] == "SAMEORIGIN"
    assert res.headers["x-content-type-options"] == "nosniff"


def test_an_unhandled_exception_is_a_plain_500_with_the_baseline():
    async def boom():
        raise RuntimeError("secret detail")

    app.add_api_route("/test-boom", boom)
    try:
        res = TestClient(app, raise_server_exceptions=False).get("/test-boom")
    finally:
        app.router.routes.pop()
    assert res.status_code == 500 and res.json() == {"detail": "Internal Server Error"}
    assert "secret detail" not in res.text
    for name, value in EXPECTED.items():
        assert res.headers[name] == value, name
