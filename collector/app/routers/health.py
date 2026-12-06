"""Liveness and readiness. Unauthenticated, cached by nothing, and free of
secrets: they say whether the process and its database are up, nothing more."""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel

from .. import __version__
from ..db.pool import get_pool

router = APIRouter(tags=["Health"])

SERVICE = "reqly-collector"
_STARTED = time.monotonic()
_NO_STORE = {"Cache-Control": "no-store, max-age=0"}

Check = Literal["ok", "error"]


class Health(BaseModel):
    status: Literal["ok"]
    service: str
    version: str
    uptimeSeconds: int
    timestamp: datetime
    checks: dict[str, Check]


class Readiness(BaseModel):
    status: Literal["ready", "unavailable"]
    database: Literal["ok", "unreachable"]
    service: str
    version: str
    uptimeSeconds: int
    timestamp: datetime
    checks: dict[str, Check]


def _common() -> dict:
    return {
        "service": SERVICE,
        "version": __version__,
        "uptimeSeconds": int(time.monotonic() - _STARTED),
        "timestamp": datetime.now(timezone.utc),
    }


async def _database_answers() -> bool:
    try:
        await asyncio.wait_for(get_pool().fetchval("SELECT 1"), timeout=2)
    except Exception:  # any failure (no pool, timeout, refused) means "not ready"
        return False
    return True


@router.get("/v1/health", response_model=Health, summary="Liveness: the process is up")
async def health(response: Response) -> dict:
    """Doesn't touch the database, so a slow database never restarts the collector."""
    response.headers.update(_NO_STORE)
    return {"status": "ok", **_common(), "checks": {"app": "ok"}}


@router.get(
    "/v1/ready",
    response_model=Readiness,
    summary="Readiness: the database answers",
    responses={503: {"model": Readiness, "description": "The database is unreachable"}},
)
async def ready(response: Response) -> dict:
    """For Kubernetes readiness probes, load balancers and the website's status line:
    a 503 takes the instance out of rotation, it doesn't restart it."""
    response.headers.update(_NO_STORE)
    up = await _database_answers()
    if not up:
        response.status_code = 503
    return {
        "status": "ready" if up else "unavailable",
        "database": "ok" if up else "unreachable",
        **_common(),
        "checks": {"app": "ok", "database": "ok" if up else "error"},
    }
