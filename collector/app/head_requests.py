"""HEAD for every GET route, as HTTP requires of a general-purpose server
(RFC 9110 9.3.2). FastAPI routes answer GET only, so an uptime checker that
sends HEAD -- many do by default -- saw 405 from /v1/ready and the dashboard
and reported the collector down.

The request runs as the GET it stands for (same auth, same status and
headers, Content-Length included) and only the body is left out.
"""

from __future__ import annotations

from starlette.types import ASGIApp, Message, Receive, Scope, Send


class HeadAsGetMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "HEAD":
            await self.app(scope, receive, send)
            return

        async def headers_only(message: Message) -> None:
            if message["type"] == "http.response.start":
                await send(message)
            elif message["type"] == "http.response.body" and not message.get("more_body", False):
                await send({"type": "http.response.body", "body": b"", "more_body": False})

        await self.app({**scope, "method": "GET"}, receive, headers_only)
