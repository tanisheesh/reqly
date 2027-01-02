# Deploying Reqly

> **Live:** [dashboard](https://reqly-eventflow-dashboard.onrender.com) · [collector](https://reqly-eventflow-collector.onrender.com/v1/health) · [website](https://reqly.tanisheesh.in) · **Hosts:** Render, AWS EC2, Vercel · **Auto-deploy:** on push to `main`

For local development, see [SETUP.md](SETUP.md). Command-by-command AWS steps (EC2 database) are in [infra/DEPLOY.md](../infra/DEPLOY.md).

---

## 1. Architecture in production

| Piece | Runs on | Notes |
|---|---|---|
| Collector | Render web service | FastAPI on uvicorn, port 8000. Applies migrations on start-up. Run **one** instance: rate limits, the Ask budget and caches are per process (scheduled jobs are claimed in the database, so a second instance doesn't repeat them) |
| Dashboard | Render | React SPA built with `VITE_COLLECTOR_URL` / `VITE_READ_KEY` |
| Database | AWS EC2 t3.micro | `timescale/timescaledb-ha:pg18` in Docker (includes the Toolkit), TLS with a self-signed certificate, set up by `infra/ec2-userdata.sh` |
| Website and docs | Vercel | `landing/build.sh` puts `landing/index.html` at `/` and builds the docs site from `landing/docs/` into `/docs/` with Zensical. The project's root directory is `landing/`, so nothing else in the repo is served |
| Packages | PyPI, npm, GHCR | `reqly`, `reqly-node`, `ghcr.io/tanisheesh/reqly-collector`, `reqly-dashboard`, the all-in-one `reqly`, and the Helm chart (see section 6) |
| DNS | GoDaddy | `reqly.tanisheesh.in` → CNAME to Vercel |

---

## 2. Environment variables

Set these in the host dashboard (never commit them). Every variable, its default and where to get it is in [SETUP.md § 2](SETUP.md#2-environment-variables) and [`.env.example`](../.env.example).

**Collector**

| Variable | Required | Notes |
|---|---|---|
| `DATABASE_URL` | ✅ | `postgresql://reqly:<password>@<host>:5432/reqly?sslmode=require` |
| `REQLY_INGEST_KEY` | ✅ | Write key for SDKs and admin API calls. The collector won't start without both keys (unless `REQLY_DEMO_MODE=true`) |
| `REQLY_READ_KEY` | ✅ | Read key compiled into the dashboard. Must differ from the ingest key |
| `CORS_ORIGINS` | ✅ | The dashboard's origin |
| `FORWARDED_ALLOW_IPS` | ✅ behind a proxy | `*` on Render, so rate limits see the real client IP |
| `GROQ_API_KEY` | ❌ | AI reports and Ask Reqly. Without it (or `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL` for another OpenAI-compatible API) reports are plain text and Ask is off |
| `PUBLIC_DASHBOARD` | ❌ | Default `false` (sign-in required); `true` for a public demo. The live demo sets it explicitly |
| `REQLY_ADMIN_PASSWORD` | ❌ | Creates the first admin when there are no users (12+ characters) |
| `ALERT_SLACK_WEBHOOK_URL` / `ALERT_DISCORD_WEBHOOK_URL` / `ALERT_TEAMS_WEBHOOK_URL` / `ALERT_PAGERDUTY_ROUTING_KEY` / `ALERT_OPSGENIE_API_KEY` / `ALERT_EMAIL_TO` / `ALERT_WEBHOOK_URL` | ❌ | Where alerts go ([channels](https://reqly.tanisheesh.in/docs/features/alerts/#channels)) |
| `METRICS_TOKEN` | ❌ | Puts the collector's `/metrics` behind a bearer token (it's open by default) |
| `INSIGHTS_SCHEDULER_ENABLED` | ❌ | `false` turns off the weekly report |

**Dashboard:** `VITE_COLLECTOR_URL` and `VITE_READ_KEY` at build time, or `REQLY_COLLECTOR_URL` and `REQLY_READ_KEY` at run time with the prebuilt image.

**Website:** none.

> After changing an env var, **redeploy**. Running deployments don't pick up new values.

---

## 3. First-time deploy

### Database (EC2)

Follow [infra/DEPLOY.md § Step 1](../infra/DEPLOY.md#step-1--launch-ec2-timescaledb). The user-data script installs Docker, adds swap, starts TimescaleDB with TLS, and refuses to run with the placeholder password. Connect with `?sslmode=require`.

### Collector and dashboard on Render

1. [dashboard.render.com](https://dashboard.render.com) → New → **Web Service** → connect `tanisheesh/reqly`, root directory `collector`, runtime Docker (`collector/Dockerfile`), or deploy the image `ghcr.io/tanisheesh/reqly-collector:<version>`
2. Add the collector env vars from section 2, deploy, and check `GET /v1/health`
3. New → **Static Site** for `dashboard/`: build command `pnpm install --frozen-lockfile && pnpm run build`, publish directory `dist`, with `VITE_COLLECTOR_URL` and `VITE_READ_KEY` set
4. Add the dashboard's URL to the collector's `CORS_ORIGINS`

### Kubernetes (Helm)

```bash
helm install reqly oci://ghcr.io/tanisheesh/charts/reqly --namespace reqly --create-namespace
```

The chart is in [`deploy/helm/reqly`](../deploy/helm/reqly): collector (1 replica, `Recreate`), dashboard, an optional TimescaleDB StatefulSet, generated keys and an optional ingress. Details: [Kubernetes docs](https://reqly.tanisheesh.in/docs/self-hosting/kubernetes/).

### Docker (self-host anywhere)

The simplest: the all-in-one image serves the API and the dashboard on one port, so there's no second service and no CORS ([deploy/all-in-one](../deploy/all-in-one/docker-compose.yml) adds TimescaleDB):

```bash
docker run -d -p 8000:8000 \
  -e DATABASE_URL="postgresql://reqly:...@db-host:5432/reqly?sslmode=require" \
  -e REQLY_INGEST_KEY=... -e REQLY_READ_KEY=... -e REQLY_ADMIN_PASSWORD=... \
  ghcr.io/tanisheesh/reqly:1.0
```

Or the two separately:

```bash
docker run -d -p 8000:8000 \
  -e DATABASE_URL="postgresql://reqly:...@db-host:5432/reqly?sslmode=require" \
  -e REQLY_INGEST_KEY=... -e REQLY_READ_KEY=... -e CORS_ORIGINS=https://reqly-dashboard.example.com \
  ghcr.io/tanisheesh/reqly-collector:1.0

docker run -d -p 5173:5173 \
  -e REQLY_COLLECTOR_URL=https://reqly.example.com -e REQLY_READ_KEY=... \
  ghcr.io/tanisheesh/reqly-dashboard:1.0
```

Images are built for linux/amd64 and arm64. Pin a version instead of `latest`.

### Website (Vercel)

1. [vercel.com/new](https://vercel.com/new) → import `tanisheesh/reqly`
2. Framework preset: **Other** · Root directory: `landing`
3. Deploy. `landing/vercel.json` runs `build.sh` (landing page plus the docs site, output in `public/`), sets security headers, and skips builds for commits that don't touch `landing/`
4. Environment variable `INDEXNOW_KEY` (Production and Preview): the same key as the repository variable. `build.sh` serves it at `/indexnow-key.txt`, which `seo-ping.yml` and the toolkit's `setup-search-indexing.ps1` check before pinging IndexNow

Besides the landing page and `/docs/`, `build.sh` publishes `/privacy/`, `/terms/`, the `404.html` page, `robots.txt`, `llms.txt`, the social card `og-image.png` (all from `landing/pages/`) and a `sitemap.xml` that lists the landing pages and every docs page.

---

## 4. Database migrations

Automatic. On start-up the collector runs every file in `collector/migrations/` that isn't recorded in its `schema_migrations` table yet, so deploying a new collector version is the migration. Migrations are forward-only.

---

## 5. Custom domain

`reqly.tanisheesh.in` is wired with the setup toolkit:

```powershell
.\scripts\setup-subdomain.ps1 -Subdomain "reqly" -Platform Vercel -VercelProject "reqly"
```

Manual fallback: add the domain in the Vercel project, then create a GoDaddy CNAME `reqly` → `cname.vercel-dns.com`. HTTPS certificates are issued automatically once DNS resolves (2–10 min). The collector and dashboard use their `onrender.com` addresses.

After a deploy that changes pages, submit the sitemap to IndexNow, Bing and Google Search Console with [setup-toolkit](https://github.com/tanisheesh/setup-toolkit)'s script, from the toolkit's folder with its `.env` loaded (each successful Production deploy also pings IndexNow and Bing on its own through `seo-ping.yml`):

```powershell
.\scripts\setup-search-indexing.ps1 -SiteUrl "https://reqly.tanisheesh.in"
```

---

## 6. Releasing packages and images

Each part has its own tag; pushing the tag runs the workflow. Versions have two numbers and start at 1.0: a feature or a fix is the next minor (`1.1`), a breaking change the next major (`2.0`). npm and Helm only take three numbers, so there the same version ends in `.0`.

| Tag | Publishes | Workflow |
|---|---|---|
| `sdk-vX.Y` | `reqly` to PyPI, plus a GitHub release | `release-sdk.yml` |
| `node-vX.Y.0` | `reqly-node` to npm with provenance, plus a GitHub release; mirror `@tanisheesh/reqly-node` on GitHub Packages | `release-sdk-node.yml`, `github-packages.yml` |
| `collector-vX.Y` | A GitHub release with the changelog section as notes; `ghcr.io/tanisheesh/reqly-collector`, `reqly-dashboard` and the all-in-one `reqly` (amd64 + arm64; tagged with the version, the commit SHA and `latest`), then the Helm chart `oci://ghcr.io/tanisheesh/charts/reqly` at `X.Y.0` | `release.yml`, `github-packages.yml` |

**Python SDK:** bump `version` in `sdk/pyproject.toml`, add a `## X.Y — YYYY-MM-DD` section to `sdk/CHANGELOG.md`, merge to `main`, then:

```bash
git tag sdk-vX.Y && git push origin sdk-vX.Y
```

The workflow refuses to publish if the tag doesn't match `pyproject.toml`, the changelog has no entry for the version, or the version is already on PyPI. It runs the SDK tests, builds and checks the package, publishes it, then creates a GitHub release with the changelog section as notes. Start it by hand from the Actions tab to dry-run everything except publishing.

**Node SDK:** the same with `sdk-node/package.json`, `sdk-node/CHANGELOG.md` and a `node-vX.Y.0` tag.

**Images:** bump `collector/pyproject.toml`, `collector/app/__init__.py` and `deploy/helm/reqly/Chart.yaml` (`appVersion` X.Y, `version` X.Y.0; CI checks they match), turn `[Unreleased]` in `CHANGELOG.md` into `[X.Y]`, merge, tag `collector-vX.Y`. Run `github-packages.yml` by hand (`publish: images`) to publish the current `main`, e.g. to retry a failed run without moving the tag.

No tokens are stored for any of this. PyPI and npm use trusted publishing (GitHub proves its identity with a short-lived OIDC token), and GHCR uses the workflow's own token.

**One-time setup (already done for this repo):**
- **PyPI:** a `pypi` environment in the repo settings, restricted to `sdk-v*` tags. A trusted publisher on [pypi.org → reqly → Publishing](https://pypi.org/manage/project/reqly/settings/publishing/) with owner `tanisheesh`, repository `reqly`, workflow `release-sdk.yml`, environment `pypi`.
- **npm:** npm only lets a package that already exists add a trusted publisher, so 0.1.0 was published by hand (`cd sdk-node && npm login && npm publish --access public`). Then npmjs.com → reqly-node → Settings → Trusted publishing → GitHub Actions with owner `tanisheesh`, repository `reqly`, workflow `release-sdk-node.yml`.
- **GHCR:** each package (`reqly`, `reqly-collector`, `reqly-dashboard`, `charts/reqly`, and the npm mirror `reqly-node`) lists this repository under Package settings → Manage Actions access, with the **Write** role.

These permissions belong to one repository, not to its name: if the repository is ever deleted and recreated, add it again on GHCR and npm, or the release fails with `permission_denied: write_package` (GHCR) or a `404` on `npm publish`. Render keeps deploying by hand but stops on push: in each service, under Settings → Source, pick any other repository, then this one again (saving the same one changes nothing). Retype the static site's build command each time, because that form resets it, and keep the collector's runtime on Docker, because the form guesses it from the repository. The build from the other repository fails, and the live version stays up.

Add the release to the root [CHANGELOG.md](../CHANGELOG.md) as well.

---

## 7. Verify a deploy

- [ ] `GET https://reqly-eventflow-collector.onrender.com/v1/ready` returns `{"status": "ready", "database": "ok"}`
- [ ] `GET /openapi.json` shows the new collector version, and `GET /v1/auth/config` says `public_dashboard: true` (the demo)
- [ ] The dashboard loads, lists services and shows charts for the last hour
- [ ] Making traffic on [EventFlow](https://eventflow-g2h5.onrender.com) shows up on the dashboard within a minute or two
- [ ] With an LLM configured, Ask Reqly answers a question
- [ ] [reqly.tanisheesh.in](https://reqly.tanisheesh.in) and [/docs/](https://reqly.tanisheesh.in/docs/) load with no console errors

### Smoke checks (curl)

Run after every collector or website deploy. Set `C` and `W` to the deployment you are checking (the defaults are the live demo). Each line prints the status code it got next to the one it expects:

```bash
C=${C:-https://reqly-eventflow-collector.onrender.com}   # your collector
W=${W:-https://reqly.tanisheesh.in}                    # your website, if any
NO_SUCH_KEY=not-a-real-key
check() {
  want=$1; url=$2; shift 2
  got=$(curl -s -o /dev/null -w '%{http_code}' --max-time 60 "$@" "$url")
  printf '%-45s %s (want %s)\n' "$url" "$got" "$want"
}

check 200 "$C/v1/health"                    # process up (a sleeping instance takes ~1 min to wake)
check 200 "$C/v1/ready"                     # database answers; 503 means it doesn't
check 200 "$C/openapi.json"                 # API reference is served
check 401 "$C/v1/services"                  # reads need a key: fails closed
check 401 "$C/v1/ingest" -X POST -d '{"service_name":"smoke","events":[]}' \
  -H 'Content-Type: application/json' -H "X-Reqly-Key: $NO_SUCH_KEY"   # unknown key refused, nothing written
check 200 "$C/v1/services" -H "X-Reqly-Key: $READ_KEY"                 # with the read key

check 200 "$W/"
check 200 "$W/docs/"
check 200 "$W/robots.txt"
check 200 "$W/sitemap.xml"
check 404 "$W/definitely-not-a-page/"
curl -sI "$W/" | grep -i '^strict-transport-security'     # HSTS header present
curl -s "$C/v1/ready"                                       # {"status":"ready","database":"ok"}
```

---

## 8. Rollback

| Host | How |
|---|---|
| Render | Service → Events → last good deploy → **Rollback** |
| Vercel | Dashboard → Deployments → pick the last good one → **Promote to Production** (or `vercel rollback`) |
| Images | Run the previous version tag (`ghcr.io/tanisheesh/reqly-collector:<previous>`) |
| PyPI / npm | Versions can't be replaced. Yank (PyPI) or deprecate (npm) the bad one and release a fix |
| Database | Migrations are forward-only. An older collector keeps working on a newer schema only when the change was additive, so restore from a backup of the EC2 volume if it wasn't |

After rolling back, note it in a commit or PR so the next push doesn't silently re-ship the broken version.

---

## 9. Monitoring & logs

- **Logs:** Render → service → Logs (collector, dashboard); `LOG_FORMAT=json` for a log pipeline. EC2: `docker logs` on the TimescaleDB container
- **Metrics:** the collector's own Prometheus metrics at `/metrics`: requests and latency per route, events ingested and rejected, database pool, late-data backlog
- **Errors:** none beyond the logs yet
- **Uptime:** none yet. Point a checker at `/v1/ready` (it fails when the database doesn't answer)
- **Reqly on Reqly:** the demo's own traffic shows up in the dashboard, so a quiet dashboard is the first sign something is off
- **Dependencies:** Renovate opens weekly update PRs, they are merged automatically once CI passes, and a maintenance report is emailed every Monday (see `.github/workflows/`)

---

## 10. Incident runbooks

Start every incident with the smoke checks above: they tell the process, the database and the website apart in a minute. Record what happened, and any rollback SHA, in a commit or PR.

### Collector down (`/v1/health` fails or times out)

1. Render → collector → Events: did a deploy just finish? If yes, roll back (section 8) and debug from the logs afterwards.
2. Render → Logs. A start-up `RuntimeError` names the missing setting ("… must be set", "OIDC sign-in: …"): fix the env var and redeploy.
3. "Could not connect to database after 30 attempts": it's the database, see the next runbook.
4. The SDKs don't hold failed batches until the collector is back: each batch gets 3 attempts a few seconds apart (Python waits 0.5 s, then 1 s), then it is dropped. Events not sent yet wait in a queue of up to 10,000 per process (the oldest are dropped when it is full). So any outage longer than a few seconds loses data, never app requests; `dropped_batches` and `dropped_events` in `client.stats()` (Python) say how much.

### Database unreachable (`/v1/ready` 503, `/v1/health` 200)

1. AWS console: is the EC2 instance running and its status checks green? Start it if it was stopped.
2. SSH in: `docker ps` (is `timescaledb` up?), `docker logs timescaledb --tail 100`, `df -h` (a full disk stops Postgres).
3. Restart it: `docker restart timescaledb`. Data lives on the EBS volume, so a container restart loses nothing.
4. Disk full: raw events are kept 14 days and dropped by the retention policy, so growth means more traffic; resize the EBS volume, or shorten retention in a new migration.
5. Check `/v1/ready` again. Batches the SDKs retried during the outage keep their original timestamps; the late-data refresher adds them to the aggregates.

### Ingest refused (SDK logs 401 / 403 / 429)

| Status | Meaning | Action |
|---|---|---|
| 401 | Unknown or revoked key | Give the service a valid ingest key |
| 403 | A key without the `ingest` scope (the read key, a read-only project key), a service that belongs to another project, or a project key that sent a backfill | Use that project's ingest key; backfills need `REQLY_INGEST_KEY` |
| 413 | Body over 16 MB (32 MB unzipped), or OTLP over 8 MiB | Smaller batches (the SDKs send at most 1,000 events each) |
| 429 | Over `RATE_LIMIT_PER_MINUTE` per project key, `RATE_LIMIT_ENV_KEY_PER_MINUTE` on the env key, or the per-IP cap | Raise the limit, or give the busiest services their own project keys |

`/metrics` counts accepted and rejected events per source; a jump in rejected with no 4xx means bad events (the response's `reasons` say why).

### Alerts not arriving

1. `ALERTS_ENABLED` on, and at least one channel set (`ALERT_SLACK_WEBHOOK_URL`, `ALERT_DISCORD_WEBHOOK_URL`, `ALERT_TEAMS_WEBHOOK_URL`, `ALERT_PAGERDUTY_ROUTING_KEY`, `ALERT_OPSGENIE_API_KEY`, `ALERT_EMAIL_TO`, `ALERT_WEBHOOK_URL`).
2. Is the alert open in the dashboard? If yes, delivery failed: the collector logs each failed send; check the webhook URL. If it's acknowledged, silenced or its route muted, reminders stop by design.
3. If no alert exists, the job didn't run or found nothing: hourly checks run at :15, SLO burn every 5 minutes. `SELECT * FROM scheduled_runs ORDER BY claimed_at DESC LIMIT 5;` shows the last claimed runs.

### LLM provider failing (Ask Reqly errors, reports plain text)

1. Render logs show "ask: model call failed" with the provider's error.
2. Model retired or renamed: set `LLM_MODEL` to a current one and redeploy. Quota or key problem: fix it at the provider.
3. Nothing else is affected: alerts, SLOs and charts don't use the LLM, and weekly reports fall back to plain text.

### A key leaked

1. Project key: Settings → API keys → revoke. It stops working within 60 s (the key cache).
2. `REQLY_INGEST_KEY` or `REQLY_READ_KEY`: generate a new one, set it on Render, redeploy, then update the SDKs, the dashboard build (`VITE_READ_KEY`) and any CI secret that holds it (deploy markers).
3. Sessions: changing a user's password ends all their sessions.

### Website down or broken

1. Vercel → Deployments: promote the last good deployment (section 8).
2. A failed build: the build log shows `build.sh`'s step; most failures are the docs build (`zensical build --strict` fails on any warning, such as a broken link).

---

## Known production limitations

- One collector instance only: rate limits, the Ask budget and caches are per process (scheduled jobs run once either way)
- The most recent ~1 minute of data isn't in the aggregates yet (continuous aggregate `end_offset`)
- With `PUBLIC_DASHBOARD` on, anyone with the dashboard URL can read every project. Meant for demos only
- AI features depend on an LLM provider (Groq by default; any OpenAI-compatible API works). Models get retired, so the model is configurable and reports fall back to plain text

---

<div align="center">

<h3>Tanish Poddar</h3>

<a href="https://tanisheesh.in"><img src="https://img.shields.io/badge/Website-tanisheesh.in-111111?style=flat-square&logo=googlechrome&logoColor=white" alt="Website"></a>
<a href="https://linkedin.com/in/tanisheesh"><img src="https://img.shields.io/badge/LinkedIn-tanisheesh-0A66C2?style=flat-square" alt="LinkedIn"></a>
<a href="https://github.com/tanisheesh"><img src="https://img.shields.io/badge/GitHub-tanisheesh-181717?style=flat-square&logo=github&logoColor=white" alt="GitHub"></a>
<a href="mailto:hi@tanisheesh.in"><img src="https://img.shields.io/badge/Email-hi%40tanisheesh.in-EA4335?style=flat-square&logo=gmail&logoColor=white" alt="Email"></a>

</div>
