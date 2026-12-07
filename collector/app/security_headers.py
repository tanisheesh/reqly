"""Baseline security headers on every response, and a strict Content-Security-Policy
for the dashboard shell served in all-in-one mode.

The API answers JSON, so nosniff, no framing and a short referrer are always safe.
The CSP is set only on dashboard pages (dashboard.py): FastAPI's /docs loads
Swagger UI from a CDN with an inline script and would break under it.
"""

from __future__ import annotations

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

BASELINE = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"strict-origin-when-cross-origin"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=(), payment=()"),
)

# Same-origin only: in all-in-one mode the dashboard calls this collector.
# Recharts sets inline style attributes, hence 'unsafe-inline' for styles only.
DASHBOARD_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; "
    "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)


async def server_error(request: Request, exc: Exception) -> Response:
    """The 500 for an unhandled exception. Starlette answers it from its
    outermost ServerErrorMiddleware, past SecurityHeadersMiddleware, so the
    baseline headers are set here; the exception itself is still logged."""
    headers = {name.decode(): value.decode() for name, value in BASELINE}
    return JSONResponse({"detail": "Internal Server Error"}, status_code=500, headers=headers)


class SecurityHeadersMiddleware:
    """Adds BASELINE to every HTTP response that doesn't set the header itself."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {name.lower() for name, _ in headers}
                headers += [(name, value) for name, value in BASELINE if name not in present]
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)
