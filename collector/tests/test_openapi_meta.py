"""The interactive API reference (/docs, /openapi.json) names the project, its owner and licence."""

from fastapi.testclient import TestClient

from app import __version__
from app.main import app

client = TestClient(app)


def test_openapi_info_has_description_contact_and_licence():
    res = client.get("/openapi.json")
    assert res.status_code == 200
    info = res.json()["info"]
    assert info["title"] == "Reqly Collector"
    assert info["version"] == __version__
    assert "X-Reqly-Key" in info["description"]
    assert info["contact"]["url"].rstrip("/") == "https://tanisheesh.in"
    assert info["license"]["name"] == "AGPL-3.0"


def test_docs_page_is_served_without_a_key():
    res = client.get("/docs")
    assert res.status_code == 200
    assert "swagger" in res.text.lower()


def test_every_operation_has_a_tag_and_declares_its_credentials():
    spec = client.get("/openapi.json").json()
    schemes = spec["components"]["securitySchemes"]
    assert schemes["ApiKeyAuth"] == {**schemes["ApiKeyAuth"], "type": "apiKey", "in": "header", "name": "X-Reqly-Key"}
    assert schemes["BearerAuth"]["scheme"] == "bearer"
    declared = {tag["name"] for tag in spec["tags"]}
    for path, operations in spec["paths"].items():
        for method, operation in operations.items():
            assert operation.get("tags"), f"{method.upper()} {path} has no tag"
            assert set(operation["tags"]) <= declared
            assert "security" in operation, f"{method.upper()} {path} declares no security"


def test_public_routes_need_no_credentials_and_ingest_needs_a_key():
    paths = client.get("/openapi.json").json()["paths"]
    for path in ("/v1/health", "/v1/ready", "/v1/auth/login", "/v1/auth/config"):
        assert all(op["security"] == [] for op in paths[path].values()), path
    assert paths["/v1/ingest"]["post"]["security"] == [{"ApiKeyAuth": []}]
    assert paths["/v1/auth/me"]["get"]["security"] == [{"BearerAuth": []}]
    assert {"ApiKeyAuth": []} in paths["/v1/alerts"]["get"]["security"]
