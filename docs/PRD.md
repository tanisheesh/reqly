# Reqly — Product Requirements Document

**Status:** Final (v2 — shipped; collector 0.14, Python SDK 0.7, Node SDK 0.5)
**Owner:** Tanish Poddar
**One-liner:** Self-hosted API monitoring that tells you what broke, when, and which deploy did it — for Python, Node.js and any OpenTelemetry stack.

---

## 1. Problem

Teams running a handful of HTTP APIs have two bad options for knowing whether those APIs are healthy. Hosted APMs (Datadog, New Relic) are priced per host and ship the data off to a vendor; lightweight self-hosted tools show charts but leave the work of explaining them to whoever is on call. When `/orders` starts failing at 3 pm, the questions are always the same — did a deploy do this, is it one host or one client, is it worse than a normal Tuesday, how much of our reliability budget is gone — and answering them means stitching together logs, deploy history and dashboards by hand.

---

## 2. Goals

1. One-line instrumentation for Python (FastAPI, Flask, Django, Starlette, Litestar, any WSGI/ASGI app), Node.js (Express, Fastify, Hono, Koa, NestJS) and serverless / edge runtimes (Cloudflare Workers, Vercel, Next.js, Deno, Bun); any other language through OpenTelemetry (OTLP/HTTP or gRPC), or no app change at all through the reverse proxy's access logs.
2. Correct latency percentiles at every level (route, service, 1h to 7d) and error rates that are current to the minute.
3. Explanations, not just charts: every alert carries the release that was running, root-cause leads (host, environment, error type, status code) and the API consumers it hit.
4. Hourly anomaly and client-error (4xx) alerts against a weekday × hour baseline, deduplicated and auto-resolved, delivered to Slack, Discord, Microsoft Teams, PagerDuty, Opsgenie, email or a webhook, and acknowledged, silenced or muted from the dashboard; a weekly AI-written report.
5. Questions in plain English (Ask Reqly) answered only from the collector's own data, with the queries behind every answer visible.
6. API-level views: SLOs and error budgets, OpenAPI drift, consumers, LLM cost per route.
7. Self-hostable with `docker compose up`, a Helm chart, or one all-in-one image plus TimescaleDB; safe by default outside demo mode; a shared collector can serve several teams with projects, scoped API keys and sign-in.
8. The SDKs are fail-open and their per-request overhead is measured and published.

---

## 3. Non-Goals (explicit scope cuts)

- **Trace views / distributed tracing UI** — Reqly ingests OTLP spans but keeps only HTTP server spans as request events; there is no span waterfall. Request-level metrics are the product; failed and slow requests keep their trace id, so an alert can point at traces in Tempo, Jaeger or Sentry.
- **Logs** — Reqly stores no log lines; it links to nothing outside its own data.
- **Request bodies, query strings, headers** — never captured. Consumer ids are hashed in the SDK; the collector never sees API keys.
- **Hosted SaaS and billing** — Reqly is self-hosted; projects and keys exist for teams sharing one collector, not for customers.
- **Horizontal scaling of the collector** — scheduled jobs are claimed in Postgres, so a second collector never repeats them, but rate limits and the Ask Reqly budget are per process: one collector is the supported setup.
- **Real-time push to the dashboard** — polling every 30–60 s is enough for this use case.

---

## 4. Users

**Primary:** Backend developers and small platform teams running a few HTTP services who want to know quickly why an endpoint degraded, on infrastructure they control.

**Secondary:** Recruiters and interviewers evaluating Reqly as a portfolio project — the live demo must show real traffic and real alerts without setup.

---

## 5. User Stories

1. *As a developer,* I add `reqly.instrument(app)` (or one middleware line in Node) and see per-route latency, errors and status codes within a minute, so that I don't need an agent or a vendor account.
2. *As an on-call engineer,* I get a Slack alert saying `/orders` errors are at 30% against a 2% norm since release `v2`, with 92% of errors on one pod and the clients affected, so that I know where to look before opening a dashboard.
3. *As a developer,* I ask "why was checkout slow yesterday afternoon?" and get an answer with the numbers and the queries behind it, so that I can verify it rather than trust it.
4. *As a team lead,* I define a 99.5% availability SLO on `/checkout` and get an alert when the error budget burns too fast, so that we react to user impact, not to every blip.
5. *As an API owner,* I upload our OpenAPI spec and see which endpoints get traffic without being documented, which documented ones nobody calls, and which clients still use deprecated ones, so that I can clean up the API safely.
6. *As a developer of an LLM feature,* I wrap my OpenAI or Anthropic client once (or record usage myself) and see cost per route, model and 1k requests, with each model priced at its own rate, so that I know which endpoint is expensive.
7. *As an admin of a shared collector,* I create a project per team with its own keys and members, so that teams only see and write their own services.
8. *As a Node, Go or Java developer,* I point my OpenTelemetry exporter at Reqly and get the same per-route metrics without installing a Reqly SDK.

---

## 6. Functional Requirements

### 6.1 SDKs

- Python: auto-detects FastAPI, Starlette, Litestar and Flask from `reqly.instrument(app)`; Django via middleware; any WSGI/ASGI app via `instrument_wsgi` / `instrument_asgi` with a route resolver.
- Node.js: `reqlyExpress`, `reqlyFastify`, `reqlyHono`, `reqlyKoa`, `reqlyNest` and `reqlyHttp` (plain node:http, Bun); ESM and CommonJS builds.
- Records method, route template (never the raw path; unmatched requests become `__unmatched__`), status, duration, error type, request/response size, release (auto-detected from CI variables), environment, optional consumer id (HMAC-hashed with the app's salt), LLM token usage per model (recorded by hand or by `instrument_openai` / `instrument_anthropic`), and the trace id of failed or slow requests (`traceparent`, `sentry-trace`, `x-b3-traceid`).
- Never raises into the host app; bounded queue; batches shipped in the background, gzipped above 1 KB (plain JSON for older collectors), with retries on 408/429/5xx.
- FastAPI and Litestar apps can upload their own OpenAPI spec (`push_openapi=True`).

### 6.2 Ingest

- `POST /v1/ingest` takes plain or gzipped JSON, validates each event independently (one bad event drops only itself) and reports reasons for rejections.
- `POST /otlp/v1/traces` accepts OTLP/HTTP protobuf or JSON (gzip), maps HTTP server spans to events (stable and legacy semantic conventions).
- Events older than 13 days are refused unless the batch is an explicit backfill; events more than 15 minutes in the future are refused.
- A new service joins the project of the key that sends its first events; another project's keys can't write to it.

### 6.3 Metrics and dashboard

- Service and route selection, 1h / 6h / 24h / 7d windows; latency (p50/p95/p99), error rate, status codes, top routes, requests/min, release markers and a releases table.
- Panels that appear when their data exists: alerts, SLOs, consumers, LLM cost, API surface (drift), Ask Reqly, weekly insights.
- Sign-in page when the dashboard isn't public, with password or single sign-on through any OIDC provider; settings for password, projects, services, API keys and members.

### 6.4 Detection and alerts

- Hourly check of the last complete hour of every route against the same weekday-hour in the previous 8 weeks; error rates tested with a Poisson tail on counts, p95 only on hours with ≥ 100 requests, z ≥ 4 with minimum effect sizes.
- A sudden spike of 401 / 403 / 422 / 429 on a route (same baseline and test) opens a client-error alert.
- Each alert includes release context (new release, before/after numbers), root-cause hints, affected consumers and sample trace ids; one open alert per route and kind, reminders every 6 h, resolved after 2 clean hours.
- On-call actions: acknowledge (no reminders), silence an alert (up to 7 days), mute a service, route or kind (up to 30 days); the read key can't use them.
- Weekly report over the whole week with the same statistics, narrated by any OpenAI-compatible LLM (plain-text fallback without one).

### 6.5 AI

- Ask Reqly answers one service's questions with nine read-only tools (stats, period comparison, breakdowns, releases, alerts, SLOs, drift, consumers, LLM cost), at most 6 tool calls, numbers in the answer verified against the tool results.
- The same tools over MCP at `/mcp` (Streamable HTTP, stateless) for coding agents, plus `list_services`; each call is checked against the caller's projects.
- An eval set (19 questions over the demo scenarios) is run by hand after prompt or model changes.

### 6.6 API depth

- SLOs: availability or latency objectives per service or route over 1–90 days; SLI, budget remaining, burn rates (5m/30m/1h/6h); fast/slow burn alerts (Google SRE workbook rules).
- OpenAPI drift: spec upload (OpenAPI 3 / Swagger 2, JSON or YAML) compared with 30 days of traffic.
- Consumers: top consumers, one consumer's routes, who an incident hit, who still calls deprecated operations.
- LLM cost: tokens and estimated cost per route, model and day from an editable price table, each model of a multi-model request at its own rate; hourly alerts when a route's cost per request or LLM traffic jumps, with the factor that rose.

### 6.7 Access control

- Ingest key (writes), read key (public dashboard reads while `PUBLIC_DASHBOARD` is on), project keys with `ingest` / `read` / `admin` scopes, dashboard users (admins see everything, members see their projects).
- Safe defaults: outside `REQLY_DEMO_MODE` the collector won't start without both keys, the dashboard needs a sign-in, and CORS is closed.

---

## 7. Acceptance Criteria

**Ingest**
- **Given** a batch of 10 events where one has no `route`, **when** the SDK posts it to `/v1/ingest`, **then** the response is `200 {"accepted": 9, "rejected": 1, "reasons": [...]}` and the 9 events are stored.
- **Given** an event older than 13 days in a normal batch, **when** it is posted, **then** it is rejected with "timestamp older than 13 days (send it as a backfill batch)" and the rest of the batch is kept.
- **Given** the same batch posted twice (an SDK retry after a timeout), **when** both arrive, **then** each event is stored once.
- **Given** a key that doesn't exist or lacks the `ingest` scope, **when** it posts events, **then** the collector answers `401`; **given** a valid project key, **when** it writes a service another project owns, **then** `403`.
- **Given** a request body over 16 MB (or 32 MB after gzip), **when** it is sent, **then** the collector answers `413` before reading the rest.

**SDKs**
- **Given** the collector is down, **when** the host app serves requests, **then** every response is unchanged and no exception reaches the app; batches are retried 3 times, then dropped and counted.
- **Given** a request to a path no route matches, **when** it is recorded, **then** its route is `__unmatched__`, never the raw path.

**Alerts**
- **Given** 8 weeks of history for a route, **when** the last complete hour's errors pass the Poisson tail test at z ≥ 4 with the minimum effect size, **then** one `anomaly` alert opens with release context, root-cause hints, consumers and trace ids, and the configured channels are notified.
- **Given** an open alert, **when** the next hours are anomalous too, **then** the same alert is updated (no second alert) and re-notified at most every 6 hours; **when** 2 clean hours follow, **then** it resolves.
- **Given** a request with only the read key, **when** it tries to acknowledge, silence or mute, **then** `403`.

**Ask Reqly and reports**
- **Given** no LLM is configured, **when** someone asks a question, **then** `503` with how to enable it; the weekly report falls back to plain text.
- **Given** the day's `ASK_DAILY_LIMIT` (200) questions are used, **when** another arrives, **then** `429` "daily question limit reached; try again tomorrow".
- **Given** an answer with a number not found in any tool result, **when** it is returned, **then** that number is flagged as unverified.

**Access**
- **Given** `REQLY_DEMO_MODE` is off and either key is unset, **when** the collector starts, **then** it refuses to start.
- **Given** `OIDC_ALLOWED_DOMAINS=example.com`, **when** someone signs in with an `other.com` address, **then** sign-in fails with a reason and no user is created.

---

## 8. Edge Cases

| Case | Behaviour |
|---|---|
| Empty `events` list, or more than 1000 | `422` from the request model |
| `service_name` missing | `422 "service_name is required"` |
| Event timestamp more than 15 min in the future | Rejected per event: "timestamp is in the future" |
| History older than 13 days | Only as a `backfill` batch, and only with the collector's own `REQLY_INGEST_KEY` (`403` for project keys) |
| More than `CONSUMER_LIMIT_PER_DAY` (1000) distinct consumer ids per service and UTC day | Later new ids are recorded as `__other__`, so an SDK sending a request id as the consumer can't flood the consumer tables |
| A request calls several LLM models | Each model's tokens are stored as a split and priced at its own rate; up to 16 models per request |
| A model missing from the price table | Reported as unpriced, never matched to a similar name |
| Route with under 100 requests in the hour | p95 isn't tested (errors still are) |
| New route, or fewer than 3 matching weekday-hours of history | No anomaly test until 3 baseline samples exist; client-error spikes also need ≥ 20 of the status in the hour |
| Two collectors on one database | Each scheduled run is claimed once in `scheduled_runs`; rate limits and the Ask budget double |
| OTLP exporter retries a failed export | Event ids come from `(traceId, spanId)`, so the retry is deduplicated |
| OTLP request with over 10,000 server spans | Refused as a whole |
| Weekly report regenerated twice within 10 min | The stored report is returned; no second LLM call |
| Demo collector unreachable | The website footer shows "Live demo status unknown"; database down (`/v1/ready` 503) shows "System Degraded" |

---

## 9. Non-Functional Requirements

- **SDK overhead:** measured on every SDK change (`bench/`); currently ~5–15 µs per request on ASGI/Fastify/Hono and ~19–33 µs on Flask and Express (p50).
- **Fail-open:** no SDK error may reach the host app's request path.
- **Correctness:** percentiles from mergeable sketches; a stray old event can't overwrite aggregate history.
- **Security:** keys and session tokens stored only as hashes; passwords argon2id; secrets only in env vars; request bodies capped at 16 MB.
- **Cost guard:** LLM calls are rate-limited per IP and capped per day (Ask), and report regeneration is cached for 10 minutes.
- **Reliability:** scheduled jobs tolerate a busy event loop (generous misfire grace) and run once per slot even with two collectors; alert and SLO state live in Postgres.
- **Operability:** the collector exposes Prometheus metrics (`/metrics`) and can log JSON (`LOG_FORMAT=json`); its image installs from a hash-pinned lock.

---

## 10. Success Metrics

| Metric | Target |
|---|---|
| Live demo | Dashboard shows real EventFlow traffic on first visit, without signing in |
| SDK overhead | Under 50 µs per request p50 on every supported framework (benchmark in CI) |
| Ask Reqly accuracy | ≥ 90% of the eval set passes after any prompt/model change |
| Install | `pip install reqly` (Python 3.11–3.14) and `npm i reqly-node` (Node 22+) work; CI tests every version |
| Alert quality | Demo scenarios (bad deploy, bad pod, Monday incident) are each detected with the right lead |

---

## 11. Quotas & Unit Economics

What one unit of use costs and what caps it. Prices are the `llm_prices.yaml` list prices for the default model (`openai/gpt-oss-120b` on Groq: $0.33 input, $0.71 output per 1M tokens); hosting is the estimate in [infra/DEPLOY.md](../infra/DEPLOY.md#estimated-aws-cost).

| Unit | Cap | Cost ceiling |
|---|---|---|
| Ask Reqly question | 5 / min per IP, `ASK_DAILY_LIMIT` = 200 / day; ≤ 5 model rounds, ≤ 6 tool calls, `max_tokens` 2000 per call | Output ≤ 10,000 tokens ≈ $0.007 (one retry per round on a malformed tool call can double it); input grows with the tool results |
| A full day of Ask at the cap | 200 questions | Output ≤ about $1.42 (2.84 with every retry) |
| Weekly report | 1 per service per week; regeneration at most every 10 min, 5 / min per IP | Output ≤ 2000 tokens ≈ $0.0014 per report |
| MCP tool call | `RATE_LIMIT_PER_MINUTE` (600) per IP | No LLM on the collector: database reads only |
| Ingested event | 600 requests / min per project key (6000 on the env key), ≤ 1000 events each | Database storage only; raw rows expire after 14 days, aggregates after 90–180 |
| Self-hosted collector + dashboard | One process each | The host's price (the demo's `render.yaml` uses Render's starter plan) |
| Database for the demo | One EC2 instance with 20 GB gp3 | About $17 / month running, about $1.60 stopped |

Without an LLM configured, every AI cost is zero: Ask Reqly is off and reports are plain text.

---

## 12. Risks & Open Questions

- **LLM price table** — checked against the providers' pricing pages in 2026-10; prices change, so it needs re-checking with new models (`LLM_PRICES_FILE` overrides it). Unknown models are unpriced, never matched to a similar name.
- **Public read key** — with `PUBLIC_DASHBOARD` on, anyone with the dashboard URL can read every project; it's meant for demos only.
- **Single instance** — rate limits, the Ask Reqly budget and caches are per process, so two collectors double them (scheduled jobs are claimed in Postgres and still run once).
- **Provider dependence** — AI features need an LLM provider (Groq by default, any OpenAI-compatible API); models get retired (Llama 3.3 already was), so the model is configurable and the reports fall back to plain text.
- **Open question:** should anomaly thresholds become per-service for low-traffic routes?

---

## 13. v2 Candidates

- **Go SDK**.
- **Shared rate limits** for multi-instance collectors.
- **SAML and SCIM** — OIDC sign-in covers most identity providers; user provisioning is still by hand or at first sign-in.

---

<div align="center">

<h3>Tanish Poddar</h3>

<a href="https://tanisheesh.in"><img src="https://img.shields.io/badge/Website-tanisheesh.in-111111?style=flat-square&logo=googlechrome&logoColor=white" alt="Website"></a>
<a href="https://linkedin.com/in/tanisheesh"><img src="https://img.shields.io/badge/LinkedIn-tanisheesh-0A66C2?style=flat-square" alt="LinkedIn"></a>
<a href="https://github.com/tanisheesh"><img src="https://img.shields.io/badge/GitHub-tanisheesh-181717?style=flat-square&logo=github&logoColor=white" alt="GitHub"></a>
<a href="mailto:hi@tanisheesh.in"><img src="https://img.shields.io/badge/Email-hi%40tanisheesh.in-EA4335?style=flat-square&logo=gmail&logoColor=white" alt="Email"></a>

</div>
