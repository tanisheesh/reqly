"""OIDC sign-in: authorization code flow with PKCE, for any OpenID Connect
provider (Google, Microsoft Entra ID, Okta, Auth0, Keycloak, authentik, ...).

1. start(): a random state, nonce and PKCE verifier, kept 10 minutes in
   oidc_flows and bound to the browser by a cookie (its hash), so a callback
   can only finish a sign-in that this browser started (no login CSRF).
   The browser goes to the provider.
2. finish(): the callback consumes the flow (once), checks the cookie,
   trades the code (plus the verifier) for tokens at the provider's token
   endpoint over TLS, and validates the ID token: signature against the
   provider's JWKS (asymmetric algorithms only), issuer, audience, azp,
   expiry and nonce. The identity is matched to a Reqly user, then a
   one-time code (60 s) goes back to the dashboard in the URL fragment.
3. redeem(): the dashboard trades that code for an ordinary session.

Users are matched by (issuer, subject) once linked. A first sign-in links
the user whose username equals the username claim (email by default; an
email the provider marks unverified is refused), or creates a member when
OIDC_AUTO_CREATE is on. OIDC_ALLOWED_DOMAINS limits sign-in by email domain.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode, urlsplit

import asyncpg

from ..config import settings
from . import accounts
from .oidc_provider import OIDCError, discovery, exchange, validate_id_token

logger = logging.getLogger("reqly.collector")

FLOW_TTL = timedelta(minutes=10)
HANDOFF_TTL = timedelta(seconds=60)
COOKIE = "reqly_oidc"
COOKIE_PATH = "/v1/auth/oidc"

@dataclass(frozen=True)
class Started:
    redirect_url: str
    browser_secret: str  # for the cookie


@dataclass(frozen=True)
class Finished:
    return_to: str
    code: str  # one-time, for the dashboard


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --- start -------------------------------------------------------------------------


def allowed_return_to(url: str) -> bool:
    """The dashboard's address: the collector's own origin (all-in-one) or
    one in CORS_ORIGINS. Anything else would make the callback an open
    redirect that hands the one-time code to another site."""
    parts = urlsplit(url)
    if parts.scheme not in ("https", "http") or not parts.netloc or parts.username or parts.password:
        return False
    origin = f"{parts.scheme}://{parts.netloc}".lower()
    callback = urlsplit(settings.oidc_redirect_url or "")
    own = f"{callback.scheme}://{callback.netloc}".lower()
    return origin == own or origin in {o.rstrip("/").lower() for o in settings.cors_origins if o != "*"}


async def start(pool: asyncpg.Pool, return_to: str) -> Started:
    if not allowed_return_to(return_to):
        raise OIDCError("return_to must be the dashboard's address (the collector's origin or one in CORS_ORIGINS)")
    doc = await discovery()
    state, nonce, verifier, browser = (secrets.token_urlsafe(32) for _ in range(4))
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    now = _now()
    await pool.execute(
        "INSERT INTO oidc_flows (state_hash, browser_hash, nonce, code_verifier, return_to, expires_at) "
        "VALUES ($1, $2, $3, $4, $5, $6)",
        _sha256(state), _sha256(browser), nonce, verifier, return_to, now + FLOW_TTL,
    )
    await pool.execute("DELETE FROM oidc_flows WHERE expires_at < $1", now)
    query = urlencode({
        "response_type": "code",
        "client_id": settings.oidc_client_id,
        "redirect_uri": settings.oidc_redirect_url,
        "scope": settings.oidc_scopes,
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    })
    endpoint = doc["authorization_endpoint"]
    return Started(f"{endpoint}{'&' if '?' in endpoint else '?'}{query}", browser)


# --- finish ------------------------------------------------------------------------


async def take_flow(pool: asyncpg.Pool, state: str, browser: str | None) -> asyncpg.Record:
    """Consumes the flow `state` names (a state works once). Raises unless it
    exists, is fresh and was started by this browser."""
    flow = await pool.fetchrow("DELETE FROM oidc_flows WHERE state_hash = $1 RETURNING *", _sha256(state or ""))
    if flow is None or flow["expires_at"] < _now():
        raise OIDCError("this sign-in expired or was already used; start again")
    if not browser or not secrets.compare_digest(_sha256(browser), flow["browser_hash"]):
        raise OIDCError("this sign-in was started in another browser; start again")
    return flow


def _username(claims: dict) -> str:
    claim = settings.oidc_username_claim
    value = claims.get(claim)
    if not isinstance(value, str) or not value.strip():
        raise OIDCError(f"the identity provider sent no {claim!r} claim (add the scope that carries it)")
    if claim == "email" and claims.get("email_verified") is False:
        raise OIDCError("the identity provider says this email address isn't verified")
    if settings.oidc_allowed_domains:
        email = claims.get("email") if claim != "email" else value
        domain = email.rsplit("@", 1)[-1].lower() if isinstance(email, str) and "@" in email else None
        if domain not in settings.oidc_allowed_domains:
            raise OIDCError("this account's email domain isn't allowed to sign in")
    try:
        return accounts.normalize_username(value)
    except accounts.AuthError:
        raise OIDCError(f"the {claim!r} claim is too long for a Reqly username (64 characters)")


async def match_user(pool: asyncpg.Pool, claims: dict) -> dict:
    """The Reqly user for this identity: linked, linked now, or created."""
    issuer, subject = settings.oidc_issuer, str(claims["sub"])
    columns = "id, username, is_admin"
    linked = await pool.fetchrow(
        f"SELECT {columns} FROM users WHERE oidc_issuer = $1 AND oidc_subject = $2", issuer, subject
    )
    username = _username(claims)  # also enforces the domain rule for linked users
    if linked is not None:
        return accounts.public(linked)
    by_name = await pool.fetchrow(
        f"SELECT {columns}, oidc_subject FROM users WHERE username = $1", username
    )
    if by_name is not None:
        if by_name["oidc_subject"] is not None:
            raise OIDCError(f"the Reqly user {username!r} is linked to another identity")
        await pool.execute(
            "UPDATE users SET oidc_issuer = $2, oidc_subject = $3 WHERE id = $1", by_name["id"], issuer, subject
        )
        logger.info("Reqly collector: linked user %r to its OIDC identity", username)
        return accounts.public(by_name)
    if not settings.oidc_auto_create:
        raise OIDCError(f"there's no Reqly user {username!r}; ask an admin to create one")
    try:
        row = await pool.fetchrow(
            f"INSERT INTO users (username, password_hash, oidc_issuer, oidc_subject) VALUES ($1, NULL, $2, $3) "
            f"RETURNING {columns}",
            username, issuer, subject,
        )
    except asyncpg.UniqueViolationError:  # a concurrent first sign-in
        raise OIDCError("this account was just created; sign in again")
    logger.info("Reqly collector: created user %r at their first OIDC sign-in", username)
    return accounts.public(row)


async def finish(pool: asyncpg.Pool, flow: asyncpg.Record, code: str) -> Finished:
    id_token = await exchange(code, flow["code_verifier"])
    claims = await validate_id_token(id_token, flow["nonce"])
    user = await match_user(pool, claims)
    handoff = secrets.token_urlsafe(32)
    now = _now()
    await pool.execute(
        "INSERT INTO oidc_handoffs (code_hash, user_id, expires_at) VALUES ($1, $2, $3)",
        _sha256(handoff), user["id"], now + HANDOFF_TTL,
    )
    await pool.execute("DELETE FROM oidc_handoffs WHERE expires_at < $1", now)
    return Finished(flow["return_to"], handoff)


async def redeem(pool: asyncpg.Pool, code: str, user_agent: str | None) -> tuple[str, datetime, dict]:
    """(token, expires_at, user) for a one-time code from finish()."""
    now = _now()
    async with pool.acquire() as conn:
        async with conn.transaction():
            user_id = await conn.fetchval(
                "DELETE FROM oidc_handoffs WHERE code_hash = $1 AND expires_at > $2 RETURNING user_id",
                _sha256(code or ""), now,
            )
            if user_id is None:
                raise OIDCError("this sign-in code expired or was already used; sign in again")
            user = await conn.fetchrow("SELECT id, username, is_admin FROM users WHERE id = $1", user_id)
            token, expires_at = await accounts.start_session(
                conn, user_id, timedelta(hours=settings.session_ttl_hours), user_agent, now
            )
    return token, expires_at, accounts.public(user)
