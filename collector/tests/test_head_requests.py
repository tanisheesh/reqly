"""HEAD answers like the GET it stands for, without a body: uptime checkers
that send HEAD saw 405 from /v1/ready and the dashboard."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import dashboard
from app.head_requests import HeadAsGetMiddleware
from app.main import app

client = TestClient(app)


def test_head_on_health_is_the_get_without_a_body():
    get, head = client.get("/v1/health"), client.head("/v1/health")
    assert head.status_code == 200 and head.content == b""
    assert head.headers["content-type"] == get.headers["content-type"]
    assert head.headers["cache-control"] == get.headers["cache-control"]
    assert head.headers["x-content-type-options"] == "nosniff"  # the outer layers still apply


def test_head_keeps_the_get_routes_auth_and_refusals():
    assert client.head("/v1/services").status_code == 401  # no key: as for GET
    assert client.head("/v1/ingest").status_code == 405  # POST-only stays refused
    assert client.head("/v1/nope").status_code == 404


def test_other_methods_pass_untouched():
    assert client.get("/v1/health").json()["status"] == "ok"
    assert client.post("/v1/health").status_code == 405


@pytest.fixture
def site(tmp_path):
    (tmp_path / "index.html").write_text("<html>shell</html>")
    site_app = FastAPI()
    dashboard.mount_dashboard(site_app, str(tmp_path))
    site_app.add_middleware(HeadAsGetMiddleware)
    return TestClient(site_app)


def test_head_on_a_dashboard_page(site):
    get, head = site.get("/settings"), site.head("/settings")
    assert head.status_code == 200 and head.content == b""
    assert head.headers["content-length"] == get.headers["content-length"] == str(len("<html>shell</html>"))
    assert head.headers["content-security-policy"] == get.headers["content-security-policy"]
