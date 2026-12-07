"""The OpenID provider side of sign-in: discovery, its signing keys, the code
exchange at its token endpoint and ID token validation. Every request has a
10 s timeout and follows no redirects."""

from __future__ import annotations

import base64
import json
import secrets
import time
from typing import Any
from urllib.parse import quote

import httpx
import jwt

from ..config import settings

_DISCOVERY_TTL = 3600.0
_LEEWAY = 60  # seconds of clock skew allowed on exp / iat
_ALGORITHMS = ["RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512", "EdDSA"]


class OIDCError(Exception):
    """A sign-in that can't go on. `reason` is written here, for the user."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


_transport: httpx.AsyncBaseTransport | None = None  # tests put a fake provider here
# "discovery": (fetched at, document); "jwks": the key set
_cache: dict[str, Any] = {}


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=_transport, timeout=10, follow_redirects=False)


def reset() -> None:
    _cache.clear()


async def _get_json(url: str) -> dict:
    async with _client() as http:
        response = await http.get(url, headers={"Accept": "application/json"})
    if response.status_code != 200:
        raise OIDCError(f"the identity provider answered {response.status_code} for {url}")
    try:
        body = response.json()
    except json.JSONDecodeError:
        raise OIDCError(f"the identity provider sent no JSON from {url}")
    if not isinstance(body, dict):
        raise OIDCError(f"the identity provider sent no JSON object from {url}")
    return body


async def discovery() -> dict:
    cached = _cache.get("discovery")
    if cached and time.monotonic() - cached[0] < _DISCOVERY_TTL:
        return cached[1]
    issuer = settings.oidc_issuer or ""
    doc = await _get_json(issuer + "/.well-known/openid-configuration")
    if (doc.get("issuer") or "").rstrip("/") != issuer:
        raise OIDCError(f"the provider's discovery document names issuer {doc.get('issuer')!r}, not {issuer!r}")
    for field in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        if not isinstance(doc.get(field), str):
            raise OIDCError(f"the provider's discovery document has no {field}")
    _cache["discovery"] = (time.monotonic(), doc)
    return doc


async def _signing_keys(kid: str | None, alg: str, refresh: bool = False) -> list[Any]:
    """The provider's keys that may have signed a token with this `kid` and
    `alg`; the set is fetched again once when none fits (keys rotated), and
    up front with refresh=True."""
    for fresh in ((True,) if refresh else (False, True)):
        if "jwks" not in _cache or fresh:
            _cache["jwks"] = await _get_json((await discovery())["jwks_uri"])
        match = []
        for data in _cache["jwks"].get("keys") or []:
            if not isinstance(data, dict) or (kid is not None and data.get("kid") != kid):
                continue
            if data.get("use") not in (None, "sig") or data.get("alg") not in (None, alg):
                continue
            try:
                match.append(jwt.PyJWK(data, algorithm=alg))
            except jwt.PyJWTError:
                continue  # a key type this alg can't use, or one PyJWT can't read
        if match:
            return match
    raise OIDCError("the ID token is signed with a key the provider doesn't publish")


# What the user is told when PyJWT rejects a token: our words, not its text.
_REJECTIONS: tuple[tuple[type[jwt.PyJWTError], str], ...] = (
    (jwt.ExpiredSignatureError, "the ID token has expired (check the server's clock)"),
    (jwt.ImmatureSignatureError, "the ID token isn't valid yet (check the server's clock)"),
    (jwt.InvalidIssuedAtError, "the ID token isn't valid yet (check the server's clock)"),
    (jwt.InvalidAudienceError, "the ID token's audience is another client"),
    (jwt.InvalidIssuerError, "the ID token comes from another issuer"),
)


def _rejection(exc: jwt.PyJWTError) -> OIDCError:
    if isinstance(exc, jwt.MissingRequiredClaimError):
        return OIDCError(f"the ID token has no {exc.claim!r} claim")  # one of our required claims
    for kind, reason in _REJECTIONS:
        if isinstance(exc, kind):
            return OIDCError(reason)
    return OIDCError("the ID token is invalid")


def _decode(id_token: str, keys: list[Any], alg: str) -> dict | None:
    """The token's claims, or None when no key's signature fits."""
    for key in keys:
        try:
            return jwt.decode(
                id_token, key, algorithms=[alg], audience=settings.oidc_client_id,
                issuer=settings.oidc_issuer, leeway=_LEEWAY,
                options={"require": ["iss", "aud", "exp", "iat", "sub"]},
            )
        except jwt.InvalidSignatureError:  # another of the candidate keys may fit
            continue
        except jwt.PyJWTError as exc:
            raise _rejection(exc)
    return None


async def exchange(code: str, verifier: str) -> str:
    doc = await discovery()
    form = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": settings.oidc_redirect_url,
        "code_verifier": verifier,
        "client_id": settings.oidc_client_id,
    }
    headers = {"Accept": "application/json"}
    if settings.oidc_client_secret:
        methods = doc.get("token_endpoint_auth_methods_supported") or ["client_secret_basic"]
        if "client_secret_basic" in methods:
            # RFC 6749 2.3.1: both form-encoded before they're joined
            pair = f"{quote(settings.oidc_client_id or '', safe='')}:{quote(settings.oidc_client_secret, safe='')}"
            headers["Authorization"] = "Basic " + base64.b64encode(pair.encode()).decode()
        else:
            form["client_secret"] = settings.oidc_client_secret
    async with _client() as http:
        response = await http.post(doc["token_endpoint"], data=form, headers=headers)
    if response.status_code != 200:
        try:
            error = response.json().get("error", "")
        except (json.JSONDecodeError, AttributeError):
            error = ""
        raise OIDCError(f"the identity provider refused the sign-in code ({response.status_code} {error})".strip())
    id_token = response.json().get("id_token")
    if not isinstance(id_token, str):
        raise OIDCError("the identity provider sent no ID token (is `openid` in OIDC_SCOPES?)")
    return id_token


async def validate_id_token(id_token: str, nonce: str) -> dict:
    try:
        header = jwt.get_unverified_header(id_token)
    except jwt.PyJWTError:
        raise OIDCError("the ID token is malformed")
    if header.get("alg") not in _ALGORITHMS:
        raise OIDCError(f"ID tokens signed with {header.get('alg')!r} aren't accepted")
    claims = _decode(id_token, await _signing_keys(header.get("kid"), header["alg"]), header["alg"])
    if claims is None:
        # A provider that rotated its key without changing the kid (or sends
        # none) still matches the cached old key: fetch the set again once.
        claims = _decode(id_token, await _signing_keys(header.get("kid"), header["alg"], refresh=True), header["alg"])
    if claims is None:
        raise OIDCError("the ID token's signature doesn't match the provider's keys")
    if not secrets.compare_digest(str(claims.get("nonce", "")), nonce):
        raise OIDCError("the ID token's nonce doesn't match this sign-in")
    audiences = claims["aud"] if isinstance(claims["aud"], list) else [claims["aud"]]
    if len(audiences) > 1 and claims.get("azp") != settings.oidc_client_id:
        raise OIDCError("the ID token was issued to another client (azp)")
    return claims
