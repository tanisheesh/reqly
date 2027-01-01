---
title: "Projects, API keys & sign-in"
description: "Share one Reqly collector between teams: projects that own services, scoped API keys, dashboard users with passwords, and single sign-on through OIDC."
---

# Projects, keys & sign-in

A single collector can serve several teams. Each team gets a **project** with its own **API keys** and **members**, and only sees its own services.

## Who can do what

| Caller | Can | Reaches |
|---|---|---|
| `REQLY_INGEST_KEY` | ingest + admin | every project |
| `REQLY_READ_KEY` (only while `PUBLIC_DASHBOARD=true`) | read | every project |
| Project key `rqk_…` | its scopes: `ingest`, `read`, `admin` | its project |
| Admin user | read + admin | every project |
| Member user | read | the projects they're a member of |

A valid key used for something its scopes don't allow gets **403**; an unknown key gets **401**.

## Turn on sign-in

Outside demo mode (collector 0.14+) the dashboard already needs a sign-in: `PUBLIC_DASHBOARD` defaults to `false`. Docker Compose runs in demo mode, where it defaults to `true`; for a shared collector, turn it off and create the first admin:

```bash
PUBLIC_DASHBOARD=false
REQLY_ADMIN_USERNAME=admin
REQLY_ADMIN_PASSWORD=at-least-12-characters
```

The admin is created at start-up when there are no users yet. More users, and password resets, from the collector's shell:

```bash
docker compose exec collector python -m app.users create-user alice           # add --admin for an admin
docker compose exec collector python -m app.users set-password alice
```

Both ask for the password in the terminal; in a script, pass it in `REQLY_NEW_PASSWORD` instead (never as an argument, where it would land in the shell history).

Passwords are hashed with argon2id. A sign-in is a bearer session (7 days by default, `SESSION_TTL_HOURS`); changing a password ends all of that user's sessions.

## Single sign-on (OIDC)

Collector 1.0+ can sign users in through any OpenID Connect provider: Google Workspace, Microsoft
Entra ID, Okta, Auth0, Keycloak, authentik and others. The dashboard then shows **Sign in with …** above
the password form; passwords keep working.

**1. Register Reqly with the provider** as a web application (confidential client) with the redirect URI

```
https://<your-collector>/v1/auth/oidc/callback
```

It's the collector's address, not the dashboard's, even when they differ. The scopes Reqly asks for are
`openid email profile`.

**2. Configure the collector:**

```bash
OIDC_ISSUER=https://accounts.google.com            # the provider's issuer URL
OIDC_CLIENT_ID=...
OIDC_CLIENT_SECRET=...
OIDC_REDIRECT_URL=https://reqly.example.com/v1/auth/oidc/callback
OIDC_NAME=Google                                   # the button says "Sign in with Google"
OIDC_ALLOWED_DOMAINS=example.com                   # who may sign in, by email domain
```

| Provider | `OIDC_ISSUER` |
|---|---|
| Google | `https://accounts.google.com` |
| Microsoft Entra ID | `https://login.microsoftonline.com/<tenant id>/v2.0` |
| Okta | `https://<your org>.okta.com` (or an authorization server's URL) |
| Auth0 | `https://<tenant>.auth0.com` (or your custom domain) |
| Keycloak | `https://<host>/realms/<realm>` |

**3. Decide who gets in.** A first sign-in is matched to the Reqly user whose username is the person's
email, and linked to their identity at the provider from then on. Create those users ahead, without a
password:

```bash
docker compose exec collector python -m app.users create-user alice@example.com --sso   # add --admin for an admin
```

Then add them to projects under **Settings → Members**. With `OIDC_AUTO_CREATE=true`, anyone the provider
signs in (and `OIDC_ALLOWED_DOMAINS` allows) gets a user at their first sign-in: a member of no project,
who sees nothing until an admin adds them to one. Without `OIDC_ALLOWED_DOMAINS`, a provider like Google
signs in *any* Google account, so set it.

How it works: the authorization code flow with PKCE. The sign-in is bound to the browser that started it
(an HttpOnly cookie on the collector), the code is traded for tokens on the collector over TLS, and the ID
token's signature (against the provider's published keys; asymmetric algorithms only), issuer, audience,
expiry and nonce are checked. An email the provider marks unverified is refused. The dashboard then trades
a one-time code (valid 60 seconds, in the URL fragment) for an ordinary Reqly session, so no session token
is ever in a URL. Sessions last `SESSION_TTL_HOURS` as with passwords; removing a user ends their access,
whatever the provider says.

The dashboard's address must be the collector's own origin (all-in-one) or listed in `CORS_ORIGINS`: the
collector only returns to those.

## Manage it from the dashboard

Signed-in admins have **Settings** in the header:

- **Projects:** create projects and move services between them
- **API keys:** create keys with scopes. A new key is shown once, with a copy button. Revoking asks you to confirm
- **Members:** add users to a project
- **Password:** change your own

With more than one project, a project switcher in the header narrows the service list.

## Or over the API

```bash
# a project
curl -X POST http://localhost:8000/v1/projects -H "X-Reqly-Key: demo-key" \
  -H "Content-Type: application/json" -d '{"slug": "payments", "name": "Payments team"}'

# an ingest key for it (returned once)
curl -X POST http://localhost:8000/v1/projects/2/keys -H "X-Reqly-Key: demo-key" \
  -H "Content-Type: application/json" -d '{"name": "checkout-api prod", "scopes": ["ingest"]}'
```

Use the `rqk_…` key as the SDK's `api_key`, or in the OTLP `x-reqly-key` header.

| Endpoint | Does |
|---|---|
| `GET /v1/projects` | Projects you can see, with their services |
| `POST /v1/projects` | Create a project |
| `PUT /v1/projects/{id}/services` | Move a service, and its data, to a project |
| `GET` / `POST /v1/projects/{id}/keys` | List or create keys |
| `POST /v1/keys/{id}/revoke` | Revoke a key |
| `GET` / `POST` / `DELETE /v1/projects/{id}/members[/{user_id}]` | Manage members |

## How services join a project

A new service joins the project of the key that sends its first events. After that, another project's keys get 403 for it (OTLP spans are rejected as a partial success). Services that had data before projects existed are in the `default` project. Move a service with `PUT /v1/projects/{id}/services`.

Keys are stored only as SHA-256 hashes; the dashboard shows a prefix to tell them apart. Revoking takes effect immediately on the collector that did it, and within 60 seconds elsewhere.
