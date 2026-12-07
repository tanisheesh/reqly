from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.routing import Route

from . import __version__, api_docs, mcp_server
from .body_limit import BodySizeLimitMiddleware
from .config import settings
from .dashboard import mount_dashboard
from .db.late_data import run_refresh_loop
from .db.pool import close_pool, create_pool
from .head_requests import HeadAsGetMiddleware
from .insights.scheduler import start_scheduler
from .logs import configure_logging
from .observability import MetricsMiddleware
from .observability import router as observability_router
from .rate_limit import RateLimitExceeded, limiter, rate_limit_exceeded_handler
from .request_errors import validation_error
from .routers import (
    alerts,
    ask,
    auth,
    deployments,
    health,
    ingest,
    insights,
    metrics,
    openapi,
    otlp,
    projects,
    proxy_logs,
    slos,
    usage,
)
from .security_headers import SecurityHeadersMiddleware, server_error
from .users.accounts import bootstrap_admin

configure_logging(settings.log_format)
logger = logging.getLogger("reqly.collector")

_scheduler = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    missing = settings.missing_keys()
    if missing:
        raise RuntimeError(
            f"{' and '.join(missing)} must be set (or REQLY_DEMO_MODE=true for the public demo keys). "
            "Generate one with: python -c \"import secrets; print(secrets.token_urlsafe(32))\""
        )
    if problems := settings.oidc_problems():
        raise RuntimeError("OIDC sign-in: " + "; ".join(problems))
    pool = await create_pool()
    logger.info("Reqly collector: db pool ready")
    await bootstrap_admin(pool, settings.admin_username, settings.admin_password)
    if not settings.public_dashboard and not await pool.fetchval("SELECT EXISTS (SELECT 1 FROM users)"):
        logger.warning(
            "PUBLIC_DASHBOARD is off but there are no users: nobody can read. "
            "Set REQLY_ADMIN_PASSWORD (or run `python -m app.users create-user`)."
        )
    late_data_task = asyncio.create_task(
        run_refresh_loop(pool, settings.late_data_refresh_seconds)
    )
    global _scheduler
    if settings.insights_scheduler_enabled or settings.alerts_enabled:
        _scheduler = start_scheduler(
            weekly=settings.insights_scheduler_enabled, hourly_alerts=settings.alerts_enabled
        )
    logger.info(
        "Reqly collector: weekly insights %s, hourly alerts %s",
        "on" if settings.insights_scheduler_enabled else "off",
        "on" if settings.alerts_enabled else "off",
    )
    grpc_server = None
    if settings.otlp_grpc_port:
        from .otlp import grpc_server as otlp_grpc  # grpcio loads only when it's on

        grpc_server = await otlp_grpc.start(settings.otlp_grpc_port)
    try:
        async with mcp_server.running():
            yield
    finally:
        if grpc_server is not None:
            await grpc_server.stop(grace=5)
        late_data_task.cancel()
        with suppress(asyncio.CancelledError):
            await late_data_task
        if _scheduler is not None:
            _scheduler.shutdown(wait=False)
        await close_pool()


app = FastAPI(
    title="Reqly Collector",
    version=__version__,
    description=(
        "Ingest and query API for Reqly, self-hosted API monitoring. SDKs and OTLP exporters send "
        "events with an `X-Reqly-Key` ingest key; the dashboard, scripts and the MCP server read "
        "with a read key, a project key or a session. Full reference: "
        "https://reqly.tanisheesh.in/docs/reference/http-api/"
    ),
    contact={"name": "Tanish Poddar", "url": "https://tanisheesh.in", "email": "hi@tanisheesh.in"},
    license_info={"name": "AGPL-3.0", "url": "https://github.com/tanisheesh/reqly/blob/main/LICENSE"},
    lifespan=lifespan,
)

app.state.limiter = limiter

# Innermost: a HEAD runs as its GET, with the body left out; the layers
# outside it (metrics, CORS, headers) still see the HEAD.
app.add_middleware(HeadAsGetMiddleware)
# Outermost: no request body above 16 MB is buffered, whatever the route.
app.add_middleware(BodySizeLimitMiddleware)
app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)
app.add_exception_handler(RequestValidationError, validation_error)
app.add_exception_handler(Exception, server_error)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Content-Type", "X-Reqly-Key", "Authorization"],
)
# Outside the others, so it also counts what they answer themselves (413, CORS).
app.add_middleware(MetricsMiddleware)
# Outermost: every response, a 413 or a CORS preflight included, gets the baseline headers.
app.add_middleware(SecurityHeadersMiddleware)

app.include_router(auth.router, tags=["Auth"])
app.include_router(ingest.router, tags=["Ingest"])
app.include_router(deployments.router, tags=["Ingest"])
app.include_router(proxy_logs.router, tags=["Ingest"])
app.include_router(otlp.router, tags=["Ingest"])
app.include_router(metrics.router, tags=["Metrics"])
app.include_router(insights.router, tags=["Insights"])
app.include_router(alerts.router, tags=["Alerts"])
app.include_router(alerts.actions_router, tags=["Alerts"])
app.include_router(slos.router, tags=["SLOs"])
app.include_router(ask.router, tags=["Ask"])
app.include_router(openapi.router, tags=["API specs"])
app.include_router(usage.router, tags=["Usage"])
app.include_router(projects.router, tags=["Projects"])
app.include_router(health.router)
app.include_router(observability_router)
api_docs.install(app)


# MCP over Streamable HTTP. Stateless JSON responses: POST only (no server-sent
# stream to GET, no session to DELETE), so the others answer 405.
app.router.routes.append(Route("/mcp", mcp_server.endpoint, methods=["POST"]))


# Last, so every API route above matches first.
if settings.dashboard_dir:
    mount_dashboard(app, settings.dashboard_dir)
