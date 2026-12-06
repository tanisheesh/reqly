from __future__ import annotations

import logging
from datetime import timedelta
from urllib.parse import quote

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Request
from fastapi.responses import PlainTextResponse, RedirectResponse
from pydantic import BaseModel, Field

from ..auth import bearer_token, current_user
from ..config import settings
from ..db.pool import get_pool
from ..logs import log_safe
from ..rate_limit import limiter
from ..users import accounts, oidc

router = APIRouter()
logger = logging.getLogger("reqly.collector")

# Password guessing is slowed per IP; argon2 makes each guess costly too.
_LOGIN_RATE_LIMIT = "10/minute"


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=1024)


class SsoCodeIn(BaseModel):
    code: str = Field(min_length=1, max_length=256)


class PasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=1, max_length=1024)


@router.get("/v1/auth/config")
async def auth_config():
    """Public: tells the dashboard whether it may read without signing in."""
    sso = {"name": settings.oidc_name} if settings.oidc_enabled else None
    return {"public_dashboard": settings.public_dashboard, "login": True, "sso": sso}


@router.post("/v1/auth/login")
@limiter.limit(_LOGIN_RATE_LIMIT)
async def login(request: Request, body: LoginIn, user_agent: str | None = Header(default=None)):
    try:
        token, expires_at, user = await accounts.login(
            get_pool(), body.username, body.password,
            timedelta(hours=settings.session_ttl_hours), user_agent=user_agent,
        )
    except accounts.AuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc))
    return {"token": token, "expires_at": expires_at.isoformat(), "user": user}


@router.post("/v1/auth/logout")
async def logout(authorization: str | None = Header(default=None)):
    token = bearer_token(authorization)
    if token:
        await accounts.logout(get_pool(), token)
    return {"signed_out": True}


@router.get("/v1/auth/me")
async def me(user: dict = Depends(current_user)):
    return {"user": user, "public_dashboard": settings.public_dashboard}


@router.post("/v1/auth/password")
@limiter.limit(_LOGIN_RATE_LIMIT)
async def change_password(request: Request, body: PasswordIn, user: dict = Depends(current_user)):
    """Changes the signed-in user's password and signs out all their sessions."""
    try:
        await accounts.change_password(get_pool(), user["id"], body.current_password, body.new_password)
    except accounts.AuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"changed": True}


# --- OIDC sign-in (app/users/oidc.py) ------------------------------------------------


def _require_oidc() -> None:
    if not settings.oidc_enabled:
        raise HTTPException(status_code=404, detail="single sign-on isn't configured")


def _back_to_dashboard(return_to: str, **fragment: str) -> RedirectResponse:
    # In the fragment: browsers don't send it to the dashboard's server or in Referer.
    target = return_to.split("#", 1)[0] + "#" + "&".join(f"{k}={quote(v, safe='')}" for k, v in fragment.items())
    response = RedirectResponse(target, status_code=303)
    response.delete_cookie(oidc.COOKIE, path=oidc.COOKIE_PATH)
    return response


@router.get("/v1/auth/oidc/start")
@limiter.limit(_LOGIN_RATE_LIMIT)
async def oidc_start(request: Request, return_to: str):
    """Sends the browser to the identity provider; it comes back to /callback."""
    _require_oidc()
    try:
        started = await oidc.start(get_pool(), return_to)
    except oidc.OIDCError as exc:
        return PlainTextResponse(f"Single sign-on: {exc.reason}", status_code=400)
    response = RedirectResponse(started.redirect_url, status_code=303)
    response.set_cookie(
        oidc.COOKIE, started.browser_secret, max_age=int(oidc.FLOW_TTL.total_seconds()), path=oidc.COOKIE_PATH,
        httponly=True, samesite="lax", secure=(settings.oidc_redirect_url or "").startswith("https://"),
    )
    return response


@router.get("/v1/auth/oidc/callback")
@limiter.limit(_LOGIN_RATE_LIMIT)
async def oidc_callback(
    request: Request, state: str = "", code: str = "", error: str = "", error_description: str = "",
    browser: str | None = Cookie(default=None, alias=oidc.COOKIE),
):
    """The provider's redirect: finishes the sign-in and returns to the
    dashboard with a one-time code (or the reason it failed)."""
    _require_oidc()
    pool = get_pool()
    try:
        flow = await oidc.take_flow(pool, state, browser)
    except oidc.OIDCError as exc:
        return PlainTextResponse(f"Single sign-on: {exc.reason}", status_code=400)
    if error:
        return _back_to_dashboard(flow["return_to"], reqly_sso_error=(error_description or error)[:200])
    try:
        finished = await oidc.finish(pool, flow, code)
    except oidc.OIDCError as exc:
        logger.warning("Reqly collector: OIDC sign-in refused: %s", log_safe(exc.reason))
        return _back_to_dashboard(flow["return_to"], reqly_sso_error=exc.reason)
    except Exception:
        logger.exception("Reqly collector: OIDC sign-in failed")
        return _back_to_dashboard(flow["return_to"], reqly_sso_error="the sign-in failed on the collector; see its logs")
    return _back_to_dashboard(finished.return_to, reqly_sso=finished.code)


@router.post("/v1/auth/oidc/exchange")
@limiter.limit(_LOGIN_RATE_LIMIT)
async def oidc_exchange(request: Request, body: SsoCodeIn, user_agent: str | None = Header(default=None)):
    """The dashboard trades the one-time code for a session, like a login."""
    _require_oidc()
    try:
        token, expires_at, user = await oidc.redeem(get_pool(), body.code, user_agent)
    except oidc.OIDCError as exc:
        raise HTTPException(status_code=401, detail=exc.reason)
    return {"token": token, "expires_at": expires_at.isoformat(), "user": user}
