"""The /mcp endpoint, driven by the official MCP client in-process: both the
initialize handshake and the 2026-07-28 per-request protocol, auth, the
service check and tool results. The database is stubbed."""

import asyncio
import dataclasses
import json

import httpx2
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from app import auth, mcp_server
from app.config import settings
from app.main import app


@pytest.fixture
def stub_db(monkeypatch):
    calls = []

    async def list_services(pool):
        return ["checkout", "search"]

    async def run_tool(pool, service, name, args, now):
        calls.append((service, name, args))
        if name == "get_breakdown" and "dimension" not in args:
            return {"error": "dimension is required"}
        return {"service": service, "tool": name, "rows": [{"route": "/orders", "requests": 42}]}

    async def lookup_key(pool, key):
        return None  # no project keys

    monkeypatch.setattr(mcp_server, "get_pool", lambda: None)
    monkeypatch.setattr(auth, "get_pool", lambda: None)
    monkeypatch.setattr(auth.projects, "lookup_key", lookup_key)
    monkeypatch.setattr(mcp_server.queries, "list_services", list_services)
    monkeypatch.setattr(mcp_server, "run_tool", run_tool)
    mcp_server.limiter.reset()
    return calls


def _transport(headers):
    client = httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://collector", headers=headers)
    return streamable_http_client("http://collector/mcp", http_client=client)


async def _session(mode, headers, script):
    async with mcp_server.running():
        async with Client(_transport(headers), mode=mode) as client:
            return await script(client)


def _text(result):
    return json.loads(result.content[0].text)


@pytest.mark.parametrize("mode", ["legacy", "auto"])  # initialize handshake / 2026-07-28 envelope
def test_tools_answer_from_the_service_s_data(stub_db, mode):
    async def script(client):
        tools = await client.list_tools()
        services = await client.call_tool("list_services", {})
        stats = await client.call_tool("get_stats", {"service": "checkout", "group_by": "route"})
        return tools, services, stats

    tools, services, stats = asyncio.run(_session(mode, {"X-Reqly-Key": settings.read_key}, script))
    by_name = {t.name: t for t in tools.tools}
    assert list(by_name)[0] == "list_services" and "get_llm_costs" in by_name and len(by_name) == 10
    assert by_name["get_breakdown"].input_schema["required"] == ["service", "dimension"]
    assert all(t.annotations.read_only_hint for t in tools.tools)
    assert _text(services) == {"services": ["checkout", "search"]}
    assert not stats.is_error and _text(stats)["rows"] == [{"route": "/orders", "requests": 42}]
    assert stub_db == [("checkout", "get_stats", {"group_by": "route"})]  # `service` is not passed on as an argument


def test_unknown_service_and_tool_errors_come_back_as_tool_errors(stub_db):
    async def script(client):
        return (
            await client.call_tool("get_stats", {"service": "billing"}),
            await client.call_tool("get_stats", {}),
            await client.call_tool("get_breakdown", {"service": "search"}),
        )

    unknown, missing, failed = asyncio.run(_session("legacy", {"X-Reqly-Key": settings.read_key}, script))
    assert unknown.is_error and "unknown service 'billing'" in _text(unknown)["error"]
    assert missing.is_error and "`service` is required" in _text(missing)["error"]
    assert failed.is_error and _text(failed) == {"error": "dimension is required"}
    assert stub_db == [("search", "get_breakdown", {})]


def _post(headers):
    async def send():
        async with mcp_server.running():
            async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://collector") as http:
                body = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
                return await http.post("/mcp", json=body, headers={"accept": "application/json, text/event-stream", **headers})

    return asyncio.run(send())


def test_credentials_and_origin_are_checked_before_mcp(stub_db, monkeypatch):
    monkeypatch.setattr(mcp_server, "settings", dataclasses.replace(settings, cors_origins=["https://dash.example"]))
    assert _post({}).status_code == 401
    assert _post({"X-Reqly-Key": "not-a-key"}).status_code == 401
    assert _post({"X-Reqly-Key": settings.ingest_key}).status_code == 403  # the ingest key can't read
    assert _post({"X-Reqly-Key": settings.read_key, "Origin": "https://evil.example"}).status_code == 403
    assert _post({"X-Reqly-Key": settings.read_key, "Origin": "https://dash.example"}).status_code == 200
    assert _post({"X-Reqly-Key": settings.read_key}).status_code == 200  # MCP clients send no Origin


def test_only_post_is_served():
    async def get():
        async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://collector") as http:
            return await http.get("/mcp", headers={"X-Reqly-Key": settings.read_key})

    assert asyncio.run(get()).status_code == 405


def test_a_failing_tool_answers_a_short_error_without_the_exception_text(stub_db, monkeypatch, caplog):
    async def run_tool(pool, service, name, args, now):
        raise RuntimeError("connection to 10.0.0.5:5432 refused, password=hunter2")

    monkeypatch.setattr(mcp_server, "run_tool", run_tool)

    async def script(client):
        return await client.call_tool("get_stats", {"service": "checkout"})

    with caplog.at_level("ERROR", logger="reqly.collector"):
        result = asyncio.run(_session("legacy", {"X-Reqly-Key": settings.read_key}, script))
    assert result.is_error
    assert "hunter2" not in result.content[0].text and "10.0.0.5" not in result.content[0].text
    assert "try again" in _text(result)["error"]
    assert "MCP tool get_stats failed" in caplog.text  # the operator still sees it


def test_a_scoped_caller_sees_and_reaches_only_its_own_services(stub_db, monkeypatch):
    async def allowed_services(principal):
        return {"search"}

    monkeypatch.setattr(mcp_server, "allowed_services", allowed_services)

    async def script(client):
        return await client.call_tool("list_services", {}), await client.call_tool("get_stats", {"service": "checkout"})

    services, other = asyncio.run(_session("legacy", {"X-Reqly-Key": settings.read_key}, script))
    assert _text(services) == {"services": ["search"]}
    assert other.is_error and "unknown service 'checkout'" in _text(other)["error"]
    assert stub_db == []  # nothing was queried for a service outside the caller's projects


def test_mcp_is_rate_limited_per_client(stub_db, monkeypatch):
    monkeypatch.setattr(mcp_server, "RATE_LIMIT", "2/minute")
    statuses = [_post({"X-Reqly-Key": settings.read_key}).status_code for _ in range(3)]
    assert statuses == [200, 200, 429]
