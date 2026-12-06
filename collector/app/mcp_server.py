"""Reqly as an MCP server: the Ask Reqly tools for MCP clients (Claude Code,
Cursor, VS Code, ...), over Streamable HTTP at /mcp.

Stateless: each request is answered on its own (both the initialize handshake
and the 2026-07-28 per-request protocol, through the official SDK), so any
collector instance can serve it. Authentication is the collector's own: a key
with the read scope in X-Reqly-Key, or a signed-in user's token as
`Authorization: Bearer`. Every tool takes a `service`, checked against the
caller's projects like the HTTP API. The tools only query the database: no
LLM call, so no Ask Reqly budget is spent.
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from starlette.datastructures import Headers
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import Receive, Scope, Send

from . import __version__
from .ask.tools import TOOL_SCHEMAS, run_tool
from .auth import Principal, allowed_services, resolve
from .config import settings
from .db import queries
from .db.pool import get_pool
from .logs import log_safe
from .rate_limit import get_remote_address, limiter

logger = logging.getLogger("reqly.collector")

RATE_LIMIT = "120/minute"  # per client IP; each call is one or two database queries

INSTRUCTIONS = (
    "Reqly monitors HTTP APIs: per-route request rates, error rates and latency percentiles, deploys, "
    "alerts, SLOs, API consumers and LLM cost. Call list_services first; every other tool takes one of "
    "those names as `service`. Times are ISO 8601 (UTC when no offset is given); raw events are kept "
    "14 days, hourly aggregates 90. Numbers come from the data, never estimated: quote them as returned."
)

_SERVICE = {"service": {"type": "string", "description": "A service name from list_services."}}


def _tools() -> list[types.Tool]:
    tools = [
        types.Tool(
            name="list_services",
            title="List services",
            description="The services this key or user can read, by name.",
            input_schema={"type": "object", "properties": {}, "required": []},
            annotations=types.ToolAnnotations(read_only_hint=True, open_world_hint=False),
        )
    ]
    for schema in TOOL_SCHEMAS:
        fn = schema["function"]
        params = fn["parameters"]
        tools.append(
            types.Tool(
                name=fn["name"],
                description=fn["description"],
                input_schema={
                    "type": "object",
                    "properties": {**_SERVICE, **params["properties"]},
                    "required": ["service", *params.get("required", [])],
                },
                annotations=types.ToolAnnotations(read_only_hint=True, open_world_hint=False),
            )
        )
    return tools


TOOLS = _tools()


def _result(payload: dict, is_error: bool = False) -> types.CallToolResult:
    text = json.dumps(payload, default=str, separators=(",", ":"))
    return types.CallToolResult(content=[types.TextContent(type="text", text=text)], is_error=is_error)


async def _readable_services(principal: Principal) -> list[str]:
    services = await queries.list_services(get_pool())
    allowed = await allowed_services(principal)
    return [s for s in services if allowed is None or s in allowed]


def _principal(ctx: Any) -> Principal:
    request = getattr(ctx, "request", None)
    principal = getattr(getattr(request, "state", None), "reqly_principal", None)
    if not isinstance(principal, Principal):  # _authenticated() always sets it
        raise RuntimeError("MCP request without an authenticated principal")
    return principal


async def list_tools(ctx: Any, params: types.PaginatedRequestParams | None) -> types.ListToolsResult:
    return types.ListToolsResult(tools=TOOLS)


async def call_tool(ctx: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
    """A tool call; a failure (the database, a bug) is logged here and answered with a
    short error, never the exception text, which the MCP SDK would otherwise send."""
    try:
        return await _call_tool(_principal(ctx), params)
    except Exception:
        logger.exception("MCP tool %s failed", log_safe(params.name))
        return _result({"error": "the tool failed on the collector; try again shortly"}, is_error=True)


async def _call_tool(principal: Principal, params: types.CallToolRequestParams) -> types.CallToolResult:
    args = dict(params.arguments or {})
    services = await _readable_services(principal)
    if params.name == "list_services":
        return _result({"services": services})
    service = args.pop("service", None)
    if not isinstance(service, str) or not service:
        return _result({"error": "`service` is required: call list_services for the names"}, is_error=True)
    if service not in services:
        return _result({"error": f"unknown service {service!r}, or not readable with these credentials"}, is_error=True)
    result = await run_tool(get_pool(), service, params.name, args, datetime.now(timezone.utc))
    return _result(result, is_error="error" in result)


server: Server = Server(
    "reqly",
    version=__version__,
    title="Reqly",
    instructions=INSTRUCTIONS,
    website_url="https://reqly.tanisheesh.in/docs/features/mcp/",
    on_list_tools=list_tools,
    on_call_tool=call_tool,
)

_manager: StreamableHTTPSessionManager | None = None


@asynccontextmanager
async def running() -> AsyncIterator[None]:
    """For the app's lifespan. A session manager runs once, so every start
    (each test client, too) gets a new one."""
    global _manager
    manager = StreamableHTTPSessionManager(app=server, json_response=True, stateless=True)
    async with manager.run():
        _manager = manager
        try:
            yield
        finally:
            _manager = None


def _origin_allowed(origin: str | None) -> bool:
    # A browser page may only reach /mcp from an origin the dashboard API
    # allows too (MCP clients send no Origin).
    return origin is None or "*" in settings.cors_origins or origin in settings.cors_origins


class _Endpoint:
    """The /mcp endpoint: authenticate, rate limit, then the MCP transport.
    An ASGI app (a class, so Starlette's Route passes the raw scope through)."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await _handle(scope, receive, send)


async def _handle(scope: Scope, receive: Receive, send: Send) -> None:
    if scope["type"] != "http":
        return
    headers = Headers(scope=scope)
    if not _origin_allowed(headers.get("origin")):
        await JSONResponse({"detail": "origin not allowed"}, status_code=403)(scope, receive, send)
        return
    request = Request(scope)
    if not limiter.check(RATE_LIMIT, "mcp", get_remote_address(request)):
        await JSONResponse({"error": f"Rate limit exceeded: {RATE_LIMIT}"}, status_code=429)(scope, receive, send)
        return
    try:
        principal = await resolve(headers.get("x-reqly-key"), headers.get("authorization"))
        if not principal.can("read"):
            raise HTTPException(status_code=403, detail="this key can't read")
    except HTTPException as exc:
        await JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)(
            scope, receive, send
        )
        return
    if _manager is None:
        await JSONResponse({"detail": "MCP is starting"}, status_code=503)(scope, receive, send)
        return
    scope.setdefault("state", {})["reqly_principal"] = principal
    await _manager.asgi_app(scope, receive, send)


endpoint = _Endpoint()
