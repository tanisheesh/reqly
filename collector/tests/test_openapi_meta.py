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
