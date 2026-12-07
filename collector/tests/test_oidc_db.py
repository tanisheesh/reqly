"""OIDC sign-in through the real app and database, against a fake identity
provider (discovery, JWKS and a token endpoint that checks PKCE and the
client secret) on httpx's mock transport. Skipped without TimescaleDB."""

import base64
import dataclasses
import hashlib
import time
import uuid
from urllib.parse import parse_qs, unquote, urlsplit

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app.config import settings
from app.db import pool as pool_module
from app.main import app
from app.routers import auth as auth_router
from app.users import accounts, oidc, oidc_provider
from tests.test_queries_db import _db_reachable

pytestmark = pytest.mark.skipif(not _db_reachable(), reason="TimescaleDB not reachable")

ISSUER = "https://idp.test/realms/acme"
CLIENT_ID = "reqly-dashboard"
SECRET = "s3cret/with+odd=chars-and-long-enough-for-hs256"
COLLECTOR = "https://reqly.test"
DASHBOARD = "https://dash.acme.test/"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class FakeProvider:
    def __init__(self):
        self.codes = {}  # code -> (claims, code_challenge)
        self.token_requests = []
        jwk = jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key(), as_dict=True)
        self.jwks = {"keys": [{**jwk, "kid": "k1", "use": "sig", "alg": "RS256"}]}

    def issue(self, authorize_url, sign_with=KEY, alg="RS256", **claims):
        query = {k: v[0] for k, v in parse_qs(urlsplit(authorize_url).query).items()}
        assert query["code_challenge_method"] == "S256" and query["client_id"] == CLIENT_ID
        now = int(time.time())
        payload = {"iss": ISSUER, "aud": CLIENT_ID, "iat": now, "exp": now + 300, "nonce": query["nonce"], **claims}
        payload = {k: v for k, v in payload.items() if v is not None}
        token = jwt.encode(payload, sign_with if alg != "HS256" else SECRET, algorithm=alg, headers={"kid": "k1"})
        code = uuid.uuid4().hex
        self.codes[code] = (token, query["code_challenge"])
        return code, query["state"]

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == ISSUER + "/.well-known/openid-configuration":
            return httpx.Response(200, json={
                "issuer": ISSUER, "authorization_endpoint": ISSUER + "/auth", "token_endpoint": ISSUER + "/token",
                "jwks_uri": ISSUER + "/certs", "token_endpoint_auth_methods_supported": ["client_secret_basic"],
            })
        if url == ISSUER + "/certs":
            return httpx.Response(200, json=self.jwks)
        if url == ISSUER + "/token":
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            self.token_requests.append(form)
            user, _, password = base64.b64decode(request.headers["authorization"].split()[1]).decode().partition(":")
            if (unquote(user), unquote(password)) != (CLIENT_ID, SECRET):
                return httpx.Response(401, json={"error": "invalid_client"})
            token, challenge = self.codes.pop(form.get("code"), (None, None))
            verifier_hash = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest())
            if token is None or verifier_hash.rstrip(b"=").decode() != challenge:
                return httpx.Response(400, json={"error": "invalid_grant"})
            assert form["redirect_uri"] == COLLECTOR + "/v1/auth/oidc/callback"
            return httpx.Response(200, json={"access_token": "at", "token_type": "Bearer", "id_token": token})
        return httpx.Response(404)


@pytest.fixture
def provider(monkeypatch):
    fake = FakeProvider()
    configured = dataclasses.replace(
        settings, oidc_issuer=ISSUER, oidc_client_id=CLIENT_ID, oidc_client_secret=SECRET,
        oidc_redirect_url=COLLECTOR + "/v1/auth/oidc/callback", cors_origins=["https://dash.acme.test"],
        oidc_allowed_domains=[], oidc_auto_create=False, oidc_name="Acme SSO",
    )
    for module in (oidc, oidc_provider, auth_router):
        monkeypatch.setattr(module, "settings", configured)
    monkeypatch.setattr(oidc_provider, "_transport", httpx.MockTransport(fake.handler))
    oidc_provider.reset()
    auth_router.limiter.reset()
    fake.configure = lambda **changes: [
        monkeypatch.setattr(module, "settings", dataclasses.replace(configured, **changes))
        for module in (oidc, oidc_provider, auth_router)
    ]
    return fake


@pytest.fixture
def client(provider):
    with TestClient(app, base_url=COLLECTOR) as c:
        c.pool = pool_module.get_pool()
        yield c
        c.portal.call(lambda: c.pool.execute("DELETE FROM users WHERE username LIKE '%@acme.test'"))


def _email():
    return f"user-{uuid.uuid4().hex[:8]}@acme.test"


def _start(client):
    r = client.get("/v1/auth/oidc/start", params={"return_to": DASHBOARD + "services?x=1"}, follow_redirects=False)
    assert r.status_code == 303, r.text
    assert r.headers["location"].startswith(ISSUER + "/auth?")
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and "samesite=lax" in cookie and "path=/v1/auth/oidc" in cookie
    return r.headers["location"]


def _callback(client, code, state):
    return client.get("/v1/auth/oidc/callback", params={"code": code, "state": state}, follow_redirects=False)


def _fragment(response):
    location = response.headers["location"]
    base, _, fragment = location.partition("#")
    return base, {k: v[0] for k, v in parse_qs(fragment).items()}


def test_sign_in_links_the_existing_user_and_gives_a_session(client, provider):
    email = _email()
    user = client.portal.call(accounts.create_user, client.pool, email, None)
    assert client.get("/v1/auth/config").json()["sso"] == {"name": "Acme SSO"}

    authorize = _start(client)
    code, state = provider.issue(authorize, sub="u-1", email=email.upper(), email_verified=True)
    r = _callback(client, code, state)
    assert r.status_code == 303
    base, fragment = _fragment(r)
    assert base == DASHBOARD + "services?x=1" and set(fragment) == {"reqly_sso"}
    assert "reqly_oidc=" in r.headers["set-cookie"] and "max-age=0" in r.headers["set-cookie"].lower()

    session = client.post("/v1/auth/oidc/exchange", json={"code": fragment["reqly_sso"]})
    assert session.status_code == 200 and session.json()["user"] == user
    me = client.get("/v1/auth/me", headers={"Authorization": f"Bearer {session.json()['token']}"})
    assert me.json()["user"]["username"] == email
    # the one-time code and the state work once
    assert client.post("/v1/auth/oidc/exchange", json={"code": fragment["reqly_sso"]}).status_code == 401
    assert _callback(client, code, state).status_code == 400
    linked = client.portal.call(
        lambda: client.pool.fetchrow("SELECT oidc_issuer, oidc_subject FROM users WHERE id = $1", user["id"])
    )
    assert tuple(linked) == (ISSUER, "u-1")
    # no password: password sign-in fails for an SSO user
    assert client.post("/v1/auth/login", json={"username": email, "password": "x" * 12}).status_code == 401

    # next time the subject alone finds the user, even under a new email
    authorize = _start(client)
    code, state = provider.issue(authorize, sub="u-1", email="renamed-" + email)
    _, fragment = _fragment(_callback(client, code, state))
    assert client.post("/v1/auth/oidc/exchange", json={"code": fragment["reqly_sso"]}).json()["user"] == user


def test_a_callback_from_another_browser_is_refused(client, provider):
    authorize = _start(client)
    code, state = provider.issue(authorize, sub="u-2", email=_email())
    client.cookies.clear()
    r = _callback(client, code, state)
    assert r.status_code == 400 and "another browser" in r.text
    assert provider.token_requests == []  # the code was never redeemed


@pytest.mark.parametrize(
    "claims, sign_with, alg, problem",
    [
        ({"nonce": "other"}, KEY, "RS256", "nonce"),
        ({"aud": "someone-else"}, KEY, "RS256", "Audience"),
        ({"aud": [CLIENT_ID, "other"], "azp": "other"}, KEY, "RS256", "another client"),
        ({"iss": "https://evil.test"}, KEY, "RS256", "issuer"),
        ({"exp": int(time.time()) - 3600}, KEY, "RS256", "expired"),
        ({}, OTHER_KEY, "RS256", "Signature"),
        ({}, None, "HS256", "aren't accepted"),
        ({"email_verified": False}, KEY, "RS256", "isn't verified"),
    ],
)
def test_bad_id_tokens_are_refused(client, provider, claims, sign_with, alg, problem):
    email = _email()
    client.portal.call(accounts.create_user, client.pool, email, None)
    authorize = _start(client)
    code, state = provider.issue(authorize, sign_with=sign_with, alg=alg, **{"sub": "u-3", "email": email, **claims})
    base, fragment = _fragment(_callback(client, code, state))
    assert base == DASHBOARD + "services?x=1" and "reqly_sso" not in fragment
    assert problem.lower() in fragment["reqly_sso_error"].lower()
    # our words, not the JWT library's exception text
    jwt_texts = ("Signature has expired", "Invalid audience", "Invalid issuer", "Signature verification failed")
    assert not any(text in fragment["reqly_sso_error"] for text in jwt_texts)


def test_a_key_rotated_under_the_same_kid_is_fetched_again(client, provider):
    email = _email()
    client.portal.call(accounts.create_user, client.pool, email, None)
    code, state = provider.issue(_start(client), sub="u-7", email=email)
    assert "reqly_sso" in _fragment(_callback(client, code, state))[1]  # the old key set is now cached
    jwk = jwt.algorithms.RSAAlgorithm.to_jwk(OTHER_KEY.public_key(), as_dict=True)
    provider.jwks = {"keys": [{**jwk, "kid": "k1", "use": "sig", "alg": "RS256"}]}
    code, state = provider.issue(_start(client), sign_with=OTHER_KEY, sub="u-7", email=email)
    assert "reqly_sso" in _fragment(_callback(client, code, state))[1]


def test_unknown_users_need_auto_create_and_an_allowed_domain(client, provider):
    email = _email()
    authorize = _start(client)
    code, state = provider.issue(authorize, sub="u-4", email=email)
    assert "ask an admin" in _fragment(_callback(client, code, state))[1]["reqly_sso_error"]

    provider.configure(oidc_auto_create=True, oidc_allowed_domains=["other.test"])
    authorize = _start(client)
    code, state = provider.issue(authorize, sub="u-4", email=email)
    assert "domain" in _fragment(_callback(client, code, state))[1]["reqly_sso_error"]

    provider.configure(oidc_auto_create=True, oidc_allowed_domains=["acme.test"])
    authorize = _start(client)
    code, state = provider.issue(authorize, sub="u-4", email=email)
    _, fragment = _fragment(_callback(client, code, state))
    user = client.post("/v1/auth/oidc/exchange", json={"code": fragment["reqly_sso"]}).json()["user"]
    assert user["username"] == email and not user["is_admin"]


def test_a_username_linked_to_another_identity_is_refused(client, provider):
    email = _email()
    client.portal.call(accounts.create_user, client.pool, email, None)
    for sub, expect in (("u-5", "reqly_sso"), ("u-6", "reqly_sso_error")):
        authorize = _start(client)
        code, state = provider.issue(authorize, sub=sub, email=email)
        assert expect in _fragment(_callback(client, code, state))[1]


def test_provider_errors_and_bad_return_addresses(client, provider):
    for return_to in ("https://evil.test/", "javascript:alert(1)", "https://user@dash.acme.test/"):
        r = client.get("/v1/auth/oidc/start", params={"return_to": return_to}, follow_redirects=False)
        assert r.status_code == 400 and "return_to" in r.text
    # the collector's own origin (all-in-one) is fine
    r = client.get("/v1/auth/oidc/start", params={"return_to": COLLECTOR + "/"}, follow_redirects=False)
    assert r.status_code == 303

    authorize = _start(client)
    state = parse_qs(urlsplit(authorize).query)["state"][0]
    r = client.get("/v1/auth/oidc/callback", params={"state": state, "error": "access_denied"}, follow_redirects=False)
    assert _fragment(r)[1] == {"reqly_sso_error": "access_denied"}


def test_off_without_an_issuer(client, monkeypatch):
    monkeypatch.setattr(auth_router, "settings", dataclasses.replace(settings, oidc_issuer=None))
    assert client.get("/v1/auth/config").json()["sso"] is None
    assert client.get("/v1/auth/oidc/start", params={"return_to": DASHBOARD}).status_code == 404
