# Local Setup — Reqly

> **Just want to try it?** Use the live demo at [reqly-eventflow-dashboard.onrender.com](https://reqly-eventflow-dashboard.onrender.com) — no setup needed.
> **Using Reqly in your app?** The [documentation site](https://reqly.tanisheesh.in/docs/) has the SDK guides, every feature and the HTTP API.
> This guide is for running the repository locally to develop Reqly.

---

## Prerequisites

- Docker + Docker Compose 2.24 or newer (it loads `.env` into the collector)
- Python 3.11+ (only needed if you want to run the SDK or collector outside Docker)
- Node.js 22+ (only needed to develop the dashboard or the Node SDK outside Docker)

---

## 1. Clone and install

```bash
git clone https://github.com/tanisheesh/reqly
cd reqly
docker compose up -d
```

That's it for the full local stack. Docker Compose starts:
1. **timescaledb** — `timescale/timescaledb-ha:pg18` (TimescaleDB + Toolkit; the collector applies `collector/migrations/` on startup)
2. **collector** — FastAPI ingest + metrics API on `http://localhost:8000`
3. **dashboard** — React SPA on `http://localhost:5173`
4. **load-generator** — backfills 8 weeks of synthetic history then generates ~2 RPS of live traffic

The load generator runs automatically so the dashboard has data immediately. Open `http://localhost:5173`, select a service, and you'll see live metrics.

---

## 2. Environment variables

Copy `.env.example` to `.env` and fill in any values you want to override. The defaults work out of the box for local development — `docker compose up` works without a `.env` at all.

```bash
cp .env.example .env
```

| Variable | Default | Where to get it |
|---|---|---|
| `POSTGRES_PASSWORD` | `localdev` | Any value — used internally by Docker Compose |
| `REQLY_DEMO_MODE` | `true` in docker-compose | Demo defaults (demo keys, public dashboard, CORS `*`). Off outside compose: the keys are then required |
| `REQLY_INGEST_KEY` | `demo-key` | Any secret string — sent by the SDK as `X-Reqly-Key` on ingest |
| `REQLY_READ_KEY` | `demo-read-key` | Sent by the dashboard to read metrics. It is compiled into the dashboard bundle, so treat it as public to dashboard viewers — it must differ from `REQLY_INGEST_KEY` |
| `GROQ_API_KEY` | *(empty)* | [console.groq.com/keys](https://console.groq.com/keys) — free tier; leave empty to use plain-text fallback for AI insights |
| `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL` | *(empty)* | Any OpenAI-compatible API instead of Groq (OpenAI, OpenRouter, Ollama) |
| `ASK_MODEL` | `LLM_MODEL` | Model for Ask Reqly; needs tool calling |
| `PUBLIC_DASHBOARD` | `true` in compose (`false` outside demo mode) | `true`: anyone with the dashboard can read (public demo). `false`: sign-in required |
| `REQLY_ADMIN_USERNAME` / `REQLY_ADMIN_PASSWORD` | `admin` / *(empty)* | First admin, created at start-up when there are no users (password 12+ characters) |
| `SESSION_TTL_HOURS` | `168` | How long a sign-in lasts |
| `CONSUMER_LIMIT_PER_DAY` | `1000` | Distinct API consumers kept per service per UTC day; later new ones are stored as `__other__`; `0` turns the cap off |
| `LLM_PRICES_FILE` | *(empty)* | YAML price table that overrides/extends `collector/app/llm/llm_prices.yaml` (USD per 1M tokens) |
| `ASK_DAILY_LIMIT` | `200` | Ask Reqly questions per day per collector (the read key is public to dashboard viewers); `0` turns Ask off |
| `CORS_ORIGINS` | `*` in compose (empty outside demo mode) | Comma-separated list of allowed origins; restrict in production |
| `INSIGHTS_SCHEDULER_ENABLED` | `true` | `false` turns off the weekly insights report |
| `ALERTS_ENABLED` | `true` | Hourly anomaly, client error and LLM cost checks and the 5-minute SLO check (open alerts appear on the dashboard) |
| `ALERT_SLACK_WEBHOOK_URL` / `ALERT_DISCORD_WEBHOOK_URL` / `ALERT_WEBHOOK_URL` | *(empty)* | Where alert notifications go; unset channels are skipped |
| `ALERT_TEAMS_WEBHOOK_URL` / `ALERT_PAGERDUTY_ROUTING_KEY` / `ALERT_OPSGENIE_API_KEY` | *(empty)* | Microsoft Teams (Workflows webhook), PagerDuty (Events API v2), Opsgenie |
| `ALERT_EMAIL_TO` / `ALERT_EMAIL_FROM` + `SMTP_*` or `RESEND_API_KEY` | *(empty)* | Email alerts through SMTP or Resend |
| `CLIENT_ERROR_ALERT_STATUSES` | `401,403,422,429` | 4xx codes whose spikes open alerts; empty turns them off |
| `TRACE_ID_SLOW_MS` / `TRACE_URL_TEMPLATE` | `1000` / *(empty)* | Which requests keep their trace id besides 4xx/5xx, and the link for one in alerts |
| `ALERT_RENOTIFY_HOURS` | `6` | Reminder interval while an alert keeps firing |
| `LLM_COST_ALERT_MIN_USD` | `1.0` (`0.4` in Compose) | Smallest extra LLM spend per route-hour (USD) worth an alert; `0` turns LLM cost alerts off |
| `DASHBOARD_URL` | `http://localhost:5173` in compose (empty otherwise) | Linked from alert messages |
| `METRICS_ENABLED` / `METRICS_TOKEN` / `LOG_FORMAT` | `true` / *(empty)* / `text` | The collector's Prometheus `/metrics` (optionally behind a bearer token) and JSON logs |
| `LATE_DATA_REFRESH_SECONDS` | `60` | How often late-arriving events (older than 1h) are materialized into the aggregates |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | Behind a proxy, the proxy's IP — lets rate limiting see the real client IP |
| `VITE_COLLECTOR_URL` | `http://localhost:8000` | Collector URL as seen from the **browser** (not the Docker network) |
| `BACKFILL_WEEKS` | `8` | Weeks of synthetic history to generate on first load-generator run |
| `BACKFILL_EVENTS_PER_HOUR` | `30` | Synthetic events per hour during backfill |
| `LIVE_RPS` | `2` | Live requests per second after the backfill |
| `DB_POOL_MIN_SIZE` / `DB_POOL_MAX_SIZE` | `2` / `10` | The collector's database connection pool |

---

## 3. No database setup required

The TimescaleDB schema (`request_events` hypertable, continuous aggregates, retention policies, `insight_reports` table) is applied automatically by the collector on startup — it runs every file in `collector/migrations/` once and records it in a `schema_migrations` table. This works the same against an external TimescaleDB instance. No manual migration step needed.

If you want to apply the schema by hand anyway:

```bash
psql postgresql://reqly:your_password@your-host:5432/reqly \
  -f collector/migrations/001_init.sql
```

---

## 4. Run locally

```bash
# Full stack (timescaledb + collector + dashboard + load-generator)
docker compose up -d

# Check everything is healthy
docker compose ps

# Collector logs
docker compose logs collector -f

# Tail load generator to see synthetic traffic
docker compose logs load-generator -f
```

- Dashboard: `http://localhost:5173`
- Collector API docs (Swagger UI): `http://localhost:8000/docs`
- Collector health: `http://localhost:8000/v1/health` (and `/v1/ready`, which also checks the database)
- Collector metrics (Prometheus): `http://localhost:8000/metrics`

---

## 5. Run the tests

CI runs all of these on every pull request; run the ones for the parts you touched. [CONTRIBUTING](../CONTRIBUTING.md#workflow) has the full workflow.

| Part | Command | Needs |
|---|---|---|
| Lint and types (Python) | `ruff check collector sdk e2e` · `(cd collector && mypy) && (cd sdk && mypy)` | `pip install ruff mypy` |
| Python SDK | `cd sdk && pip install -e ".[dev]" && pytest` | Python 3.11+ |
| Node SDK | `cd sdk-node && pnpm install --frozen-lockfile && pnpm test` | Node 22+, pnpm |
| Collector | `cd collector && pip install -e ".[dev]" && pytest tests` | Python 3.12; DB tests skip unless TimescaleDB answers at `DATABASE_URL` (`docker compose up timescaledb -d`) |
| Dashboard | `cd dashboard && pnpm install --frozen-lockfile && pnpm run lint && pnpm test && pnpm run build` | Node 22 |
| Helm chart | `helm lint deploy/helm/reqly` | Helm 3 |
| End to end | `pytest e2e` | Collector and SDK installed, Node SDK built, TimescaleDB running |
| Website | `cd landing && pnpm install --frozen-lockfile && sh build.sh && pnpm exec playwright install chromium && pnpm run test:e2e` | Python 3.12 (docs build), Node 22 |

The website tests serve `landing/public/` the way Vercel does and check every page at 375 px and 1280 px: no console errors, no horizontal scroll, no serious or critical axe findings, plus robots.txt, the sitemap, a real 404, the social card and the footer.

---

## 6. Use it

With the stack running, everything else is on the documentation site:

| To | See |
|---|---|
| Instrument a Python, Node.js or OpenTelemetry app | [Python](https://reqly.tanisheesh.in/docs/instrument/python/) · [Node.js](https://reqly.tanisheesh.in/docs/instrument/node/) · [OpenTelemetry](https://reqly.tanisheesh.in/docs/instrument/opentelemetry/) |
| Trigger the weekly report on demand | [Alerts & weekly report](https://reqly.tanisheesh.in/docs/features/alerts/#weekly-report) |
| Define SLOs | [SLOs & error budgets](https://reqly.tanisheesh.in/docs/features/slos/) |
| Upload an OpenAPI spec | [OpenAPI drift](https://reqly.tanisheesh.in/docs/features/openapi-drift/) |
| Set up projects, keys and sign-in | [Projects, keys & sign-in](https://reqly.tanisheesh.in/docs/self-hosting/access/) |
| Call the API | [HTTP API](https://reqly.tanisheesh.in/docs/reference/http-api/), or Swagger UI at `http://localhost:8000/docs` |

The local stack accepts the ingest key `demo-key` and the read key `demo-read-key`. The demo creates SLOs and uploads an OpenAPI spec for both demo services on start-up.

---

## 7. Deploy to production

See [DEPLOY.md](DEPLOY.md) for how the live demo runs (Render, EC2, Vercel), production env vars, the prebuilt images (including the all-in-one `ghcr.io/tanisheesh/reqly`), releases, rollback and monitoring. Outside docker-compose the collector is locked down by default: it needs both keys, and the dashboard a sign-in, unless `REQLY_DEMO_MODE=true`.

---

## Upgrading an existing local stack

Reqly 0.16 moved local development to Postgres 18 (`timescale/timescaledb-ha:pg18`) on a new volume, `timescale_pg18_data`: `docker compose up -d` starts with an empty database and the load generator backfills it. Remove the old one with `docker volume rm reqly_timescale_ha_data` once you don't need it.

Before that, the database image moved to `timescale/timescaledb-ha:pg16`, which runs as a different user and keeps its data in a different directory, so it uses a new volume (`timescale_ha_data`). After pulling, `docker compose up -d` starts with an empty database and the load generator backfills it again. The old volume is no longer used; remove it with `docker volume rm reqly_timescale_data` once you don't need it.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Collector exits with "REQLY_INGEST_KEY and REQLY_READ_KEY must be set (or REQLY_DEMO_MODE=true for the public demo keys)" (or just one of them) | Outside docker compose the collector refuses to start without keys | Set both keys (the error prints a command that makes one), or `REQLY_DEMO_MODE=true` for a local demo |
| Collector exits with "OIDC sign-in: …" | An OIDC setting is missing or inconsistent | Fix the setting the message names, or unset `OIDC_ISSUER` ([Projects, keys & sign-in](https://reqly.tanisheesh.in/docs/self-hosting/access/)) |
| "DB not ready (attempt n/30)" then "Could not connect to database after 30 attempts" | TimescaleDB isn't up or `DATABASE_URL` is wrong | `docker compose ps`; check host, port, password; on EC2 add `?sslmode=require` |
| `GET /v1/ready` answers 503 `{"database": "unreachable"}` | The collector is up but the database didn't answer within 2 s | Same as above; `/v1/health` stays 200 because it only checks the process |
| Port 5432, 8000 or 5173 already in use | Another Postgres or dev server is running | Stop it, or change the published port in `docker-compose.yml` |
| Dashboard asks to sign in | `PUBLIC_DASHBOARD` is off (the default outside demo mode) | Create a user: `docker compose exec collector python -m app.users create-user alice --admin` |
| Dashboard shows network errors in the browser console | It is served from an origin the collector's CORS doesn't allow | Add the dashboard's origin to `CORS_ORIGINS` |
| SDK logs "collector rejected batch with 401, dropping" | Wrong key, or a project key without the `ingest` scope | Use an ingest key (`REQLY_INGEST_KEY` or a project key with `ingest`) |
| SDK logs "collector rejected batch with 403" | The service already belongs to another project | Use that project's key, or move the service in Settings |
| SDK logs "dropped a batch of n events after 3 attempts" | Collector unreachable or answering 5xx/429 | Check `collector_url` and the collector's logs; `client.stats()` shows `shipped_events`, `dropped_events` and `dropped_batches` |
| Events accepted but `rejected` > 0 with "timestamp older than 13 days" | Old data sent as a normal batch | Send history as a backfill batch with the collector's own key |
| Charts are empty for the last minute | The aggregates end 1 minute before now | Wait a minute |
| 7-day chart and weekly report are empty after the first start | The backfill is still being materialized | Give it a few minutes (see below) |
| Ask Reqly answers 503 | No LLM configured | Set `GROQ_API_KEY`, or `LLM_BASE_URL` (+ `LLM_API_KEY`, `LLM_MODEL`) |
| Website build fails on Python 3.14 | The docs dependencies don't install there yet; CI builds with 3.12 | Build in `python:3.12-slim`: `docker run --rm -v "$PWD:/repo" -w /repo/landing python:3.12-slim sh build.sh` |

## Known local-only limitations

- The load generator is a Docker service, not a real app — it generates synthetic traffic patterns. To see AI insights from real traffic, instrument your own app or run the [EventFlow demo](https://github.com/tanisheesh/EventFlow).
- An LLM (`GROQ_API_KEY`, or `LLM_BASE_URL` + `LLM_MODEL`) is required for AI-written insights. Without it the insights panel shows plain-text statistical findings — fully functional, just not LLM-narrated.
- The continuous aggregate `end_offset` is 1 minute, so the most recent ~1 minute of data may not appear in dashboard queries (it's in the raw table but not yet in the aggregate). This is expected TimescaleDB behavior.
- On first start, the load generator backfills weeks of history. The collector materializes it into the aggregates in the background (about a minute per few weeks of demo data), so the 7d chart and AI insights fill in shortly after the backfill finishes. Re-running the backfill doesn't duplicate data — events are deterministic and deduplicated.

---

<div align="center">

<h3>Tanish Poddar</h3>

<a href="https://tanisheesh.in"><img src="https://img.shields.io/badge/Website-tanisheesh.in-111111?style=flat-square&logo=googlechrome&logoColor=white" alt="Website"></a>
<a href="https://linkedin.com/in/tanisheesh"><img src="https://img.shields.io/badge/LinkedIn-tanisheesh-0A66C2?style=flat-square" alt="LinkedIn"></a>
<a href="https://github.com/tanisheesh"><img src="https://img.shields.io/badge/GitHub-tanisheesh-181717?style=flat-square&logo=github&logoColor=white" alt="GitHub"></a>
<a href="mailto:hi@tanisheesh.in"><img src="https://img.shields.io/badge/Email-hi%40tanisheesh.in-EA4335?style=flat-square&logo=gmail&logoColor=white" alt="Email"></a>

</div>
