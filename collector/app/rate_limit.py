from __future__ import annotations

import functools
import hashlib
import hmac
from collections.abc import Callable
from typing import Any

from fastapi.responses import JSONResponse
from limits import RateLimitItem, parse
from limits.storage import MemoryStorage
from limits.strategies import FixedWindowRateLimiter
from starlette.requests import Request

from .config import settings


def get_remote_address(request: Request) -> str:
    return request.client.host if request.client else "127.0.0.1"


class RateLimitExceeded(Exception):
    def __init__(self, limit: RateLimitItem) -> None:
        super().__init__(str(limit))
        self.detail = str(limit)


async def rate_limit_exceeded_handler(request: Request, exc: Exception) -> JSONResponse:
    detail = exc.detail if isinstance(exc, RateLimitExceeded) else str(exc)
    return JSONResponse({"error": f"Rate limit exceeded: {detail}"}, status_code=429)


class Limiter:
    """Per-route fixed-window limits on `limits`' in-memory storage, as
    decorators. A limit is a string ("5/minute") or a function of the key that
    returns one. Stacked decorators each apply, outermost first."""

    def __init__(self, key_func: Callable[[Request], str]) -> None:
        self.key_func = key_func
        self._storage = MemoryStorage()
        self._window = FixedWindowRateLimiter(self._storage)

    def reset(self) -> None:
        self._storage.reset()

    def check(self, limit: str, scope: str, key: str) -> bool:
        """Counts one hit; False once `limit` is used up (for non-route callers)."""
        return self._window.hit(parse(limit), scope, key)

    def limit(
        self, limit: str | Callable[[str], str], key_func: Callable[[Request], str] | None = None
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        key_of = key_func or self.key_func

        def decorate(endpoint: Callable[..., Any]) -> Callable[..., Any]:
            scope = f"{endpoint.__module__}.{endpoint.__qualname__}"

            @functools.wraps(endpoint)  # FastAPI reads the endpoint's signature through __wrapped__
            async def limited(*args: Any, **kwargs: Any) -> Any:
                request = kwargs.get("request")
                if not isinstance(request, Request):
                    request = next((a for a in args if isinstance(a, Request)), None)
                if request is None:
                    raise TypeError(f"{scope}: a rate-limited endpoint needs a `request: Request` parameter")
                key = key_of(request)
                item = parse(limit(key) if callable(limit) else limit)
                if not self._window.hit(item, scope, key):
                    raise RateLimitExceeded(item)
                return await endpoint(*args, **kwargs)

            return limited

        return decorate

# In-memory, single-instance limiter -- enough to demonstrate the concept
# without needing Redis-backed distributed rate limiting. Explicitly does
# NOT scale horizontally as-is; that's a documented tradeoff, not an
# oversight (see ARCHITECTURE.md §3).
#
# The default key is the client IP: right for Ask Reqly, insights and login,
# whose callers share one public read key (limiting by key there would let
# one visitor use up everyone's budget).
limiter = Limiter(key_func=get_remote_address)

RATE_LIMIT = f"{settings.rate_limit_per_minute}/minute"

# --- ingest: per API key ---------------------------------------------------------
# Services behind one NAT or in one cluster share an IP, so ingest is limited
# per key. Each project key gets RATE_LIMIT; the env ingest key, shared by every
# service that uses it, gets RATE_LIMIT_ENV_KEY_PER_MINUTE. A per-IP cap on top
# keeps a client from dodging the limit by sending made-up keys.
ENV_KEY_BUCKET = "ingest:env-key"
ENV_KEY_LIMIT = f"{settings.rate_limit_env_key_per_minute}/minute"
INGEST_IP_LIMIT = f"{settings.rate_limit_ingest_per_ip_per_minute}/minute"


def ingest_key(request: Request) -> str:
    return ingest_bucket(request.headers.get("x-reqly-key") or "", get_remote_address(request))


def ingest_bucket(key: str, ip: str) -> str:
    """The ingest limit's bucket for a key (or, without one, the client IP)."""
    if not key:
        return "ingest:ip:" + ip
    if hmac.compare_digest(key.encode(), settings.ingest_key.encode()):
        return ENV_KEY_BUCKET
    # hashed: the limiter's storage never holds a key
    return "ingest:key:" + hashlib.sha256(key.encode()).hexdigest()[:24]


def ingest_limit(key: str) -> str:
    return ENV_KEY_LIMIT if key == ENV_KEY_BUCKET else RATE_LIMIT
