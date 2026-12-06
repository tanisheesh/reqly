# Engineering Decisions — Reqly

Why Reqly is built the way it is — the questions an interviewer or a reviewer would ask, with
the tradeoff each answer cost.

---

## Decision 1 — Z-score anomaly detection before the LLM, not LLM-first

**Context:** The AI insights feature needs to surface which routes degraded and when. The obvious approach is to send raw or aggregated metrics to the LLM and ask it to find anomalies. The alternative is to run statistical detection first and only send confirmed findings to the LLM.

**Decision:** Z-score over a day-of-week × hour-of-day seasonal baseline runs first. The LLM receives only the pre-filtered anomaly list — never raw metrics.

**Reason:** Sending raw metrics to an LLM and asking it to spot problems means the model can hallucinate patterns (a 2% error rate on Monday looks "notable" without a baseline). It also costs money on every weekly run even when nothing is wrong — the LLM call only happens when there are actual deviations to explain. Z-score is deterministic and auditable: every finding in the report can be traced back to a specific `(route, day_of_week, hour)` cell with a numeric z-score. That's defensible in an incident review in a way that "the LLM said so" is not.

**Tradeoff:** Z-score over a seasonal grid requires at least 3 baseline samples per `(route, dow, hour)` cell to avoid false positives on thin data. New routes or routes with low traffic in specific time slots produce no anomalies even if something changes. This is by design — insufficient data produces no signal rather than a false alarm — but it means the tool is less useful in the first 3–4 weeks of deployment.

**Options considered:**

| Option | For | Against |
|---|---|---|
| LLM reads raw metrics and finds anomalies | Flexible, no statistics code | Can invent patterns without a baseline; costs a call every week even when nothing is wrong; not auditable |
| Static thresholds (e.g. error rate > 5%) | Simple | Ignores weekly seasonality: Monday 9 am and Sunday 3 am get the same bar |
| **Statistical test over a weekday × hour baseline, LLM only narrates** (chosen) | Deterministic, traceable to a cell and a z-score, LLM cost only when there is something to explain | Needs 3+ weeks of history per cell |

**Revisit when:** false positives on the demo scenarios rise above the ~1 per 20 weeks the current thresholds target, or low-traffic services need per-service thresholds (open question in the PRD).

---

## Decision 2 — Fail-open SDK design (self-disable rather than raise)

**Context:** The SDK runs inside the instrumented application's process. Any exception that escapes the SDK becomes an unhandled error in the application's request path, which means Reqly could cause production incidents in the apps it's supposed to observe.

**Decision:** Every public SDK method (`record_request`, `shutdown`, buffer operations, shipper calls) is wrapped so that on the first internal failure, the SDK logs once at WARNING level and sets `_disabled = True`. All subsequent calls are no-ops.

**Reason:** The SDK is instrumentation — it has no business crashing the host. A metric not captured is an acceptable loss. A 500 returned to a user because Reqly's background thread hit an unexpected state is not. The daemon thread design compounds this: it dies with the main process (no orphan threads), and all outbound HTTP calls carry explicit per-phase timeouts (connect 1 s, read 2 s, write 2 s) — a slow or unreachable collector cannot make the host application wait.

**Tradeoff:** Self-disabling means a misconfiguration (wrong collector URL, wrong API key) will silently produce no data after the first WARNING log. This is harder to debug than an exception at startup. The client returned by `reqly.instrument()` has `stats()` with the disabled flag and event counters, so developers can check instrumentation health — but only if they know to look.

**Options considered:**

| Option | For | Against |
|---|---|---|
| Raise on misconfiguration or internal errors | Loud, easy to debug | An observability library can take down the app it observes |
| **Log once, self-disable, never raise** (chosen) | The host's request path is never affected | A wrong URL or key fails quietly after one WARNING |

**Revisit when:** never for the request path. If silent misconfiguration becomes a common support issue, add a louder start-up check that still doesn't raise.

---

## Decision 3 — TimescaleDB over regular Postgres

**Context:** Reqly stores one row per HTTP request. At any real traffic volume that's millions of rows quickly. Every dashboard query is a time-range aggregation (p95 latency over the last 6 hours, grouped by route) — the exact worst case for a regular Postgres table without very careful indexing.

**Decision:** TimescaleDB hypertable for `request_events` (1-day chunks), with continuous aggregates pre-computing per-minute and per-hour rollups.

**Reason:** Hypertables partition the data into time-based chunks automatically — a 6-hour query touches only the last 6 chunks rather than scanning the full table. Continuous aggregates run the heavy `percentile_cont()` aggregation on insert rather than on every dashboard load, so dashboard queries hit a pre-computed materialized view instead of the raw event table. The wire protocol and query language are identical to standard Postgres — no new ORM, no migration friction, and asyncpg works unchanged.

**Tradeoff:** TimescaleDB requires the TimescaleDB extension, which means the standard Postgres Docker image isn't enough. This adds a small operational dependency — self-hosters need to use the `timescale/timescaledb-ha` image (TimescaleDB plus the Toolkit, which provides the mergeable percentile sketches). Managed Postgres offerings (Neon, Supabase, RDS) don't include TimescaleDB, so production deployment requires either EC2 or a TimescaleDB Cloud account. This is documented and mitigated by the provided EC2 user-data script that auto-installs everything.

**Options considered:**

| Option | For | Against |
|---|---|---|
| Plain Postgres with indexes | Runs on any managed Postgres | Time-range aggregations scan the table; percentiles recomputed on every load |
| A columnar store (e.g. ClickHouse) | Very fast analytics at volume | A second database to run and a different SQL dialect, for one self-hosted collector |
| **TimescaleDB hypertable + continuous aggregates** (chosen) | Chunked by time, rollups computed on insert, plain Postgres wire protocol and asyncpg | Needs the extension (and the Toolkit for sketches); most managed Postgres lacks it |

**Revisit when:** a target platform only offers Postgres without the extension, or ingest outgrows one Postgres instance (see ARCHITECTURE § 10).

---

## Decision 4 — Bounded cardinality: route templates over raw paths

**Context:** The SDK captures the route for each request. The naive approach is to capture the raw URL path (`/users/12345`). The alternative is to capture the framework's matched route template (`/users/{id}`).

**Decision:** Use the framework's matched route template. Unmatched paths (404s, probes) collapse to a single `__unmatched__` bucket.

**Reason:** If Reqly stored raw paths, `/users/1` through `/users/1000000` each become a distinct metric label. A service with a million users generates a million distinct "routes" — storage explodes, every aggregate query becomes meaningless noise, and the dashboard's "top routes" table becomes useless. Cardinality stays O(number of routes defined in the app), not O(unique URLs ever requested), regardless of traffic volume. Every supported framework exposes the matched template after routing, so this is free — e.g. `scope["route"].path` (FastAPI), `request.url_rule.rule` (Flask), `resolver_match.route` (Django), `req.route.path` (Express), `routeOptions.url` (Fastify); generic WSGI/ASGI apps pass a `route_resolver`.

**Tradeoff:** Route templates require the framework to have successfully matched the request. 404s and unrecognized paths get no template — they collapse into `__unmatched__`, which means you can count unmatched traffic but can't distinguish `/old-endpoint` from `/robots.txt` in the metrics. For v1 this is acceptable; a future improvement could use a per-service allowlist of "known unmatched" routes.

**Options considered:**

| Option | For | Against |
|---|---|---|
| Raw URL path | No framework integration needed | Unbounded cardinality: one "route" per user id |
| Normalise paths with regexes (ids, UUIDs) | Works without a router | Guesswork; misses slugs and composite ids |
| **Framework's matched route template** (chosen) | Cardinality bounded by the app's routes; free in every supported framework | Unmatched paths collapse into `__unmatched__` |

**Revisit when:** users need to tell unmatched paths apart (probes vs a removed endpoint); then a per-service allowlist of known unmatched paths.

---

## Decision 5 — Pure ASGI middleware over Starlette's BaseHTTPMiddleware

**Context:** FastAPI is a Starlette app. Starlette's `BaseHTTPMiddleware` is the documented way to add middleware, but it has a known limitation: it buffers streaming response bodies before passing them to the next middleware.

**Decision:** Implement `ReqlyASGIMiddleware` as a raw ASGI callable that wraps `send` rather than subclassing `BaseHTTPMiddleware`.

**Reason:** `BaseHTTPMiddleware` buffers the entire response body to enable before/after access. For apps that stream large responses (file downloads, server-sent events, chunked JSON), this turns a streaming response into an in-memory buffer, doubling memory use and breaking streaming semantics. The raw ASGI approach wraps only the `send` callable to intercept the `http.response.start` message (which carries the status code) — the response body is never touched. Duration is measured from before calling the inner app to after the `finally` block, which fires when the response is fully sent.

**Tradeoff:** Raw ASGI middleware is lower-level than `BaseHTTPMiddleware` — error propagation and edge cases (WebSocket upgrades, HTTP/2 push) need to be handled explicitly. The current implementation handles `scope["type"] != "http"` by passing through, which covers the common cases. WebSocket metrics are not captured in v1.

**Options considered:**

| Option | For | Against |
|---|---|---|
| Starlette `BaseHTTPMiddleware` | Documented, simple before/after hooks | Buffers streaming bodies, breaking SSE and large downloads |
| **Raw ASGI callable wrapping `send`** (chosen) | Never touches the body; streaming unchanged | Lower level; WebSocket and other scope types passed through unmeasured |

**Revisit when:** WebSocket metrics are needed; they would be a separate scope handler, not a reason to buffer.

---

## Decision 6 — Mergeable percentile sketches over percentile_cont

**Context:** Continuous aggregates stored `percentile_cont` per route per minute. Percentiles can't be combined, so the service-level p95 was the max of the route p95s and a 7-day p95 the max of minute p95s — upper bounds that overstate latency, sometimes by an order of magnitude (a slow, rare route dominates).

**Decision:** Store a UddSketch per (minute, service, environment, route, method) via the TimescaleDB Toolkit and roll it up at query time.

**Reason:** Sketches merge exactly across routes and time, so every level gets a real percentile. `uddsketch(1000, 0.005)` measured within ~0.2% of exact p50/p95/p99 on log-normal latencies at ~130 bytes per route-minute; the Toolkit's default `percentile_agg` was ~2% off at p95.

**Tradeoff:** Needs the Toolkit (`timescaledb-ha` image or Timescale Cloud). The migration detects it and the collector falls back to the old views without it, so plain `timescale/timescaledb` installs keep working.

**Options considered:**

| Option | For | Against |
|---|---|---|
| `percentile_cont` per route-minute | No extension beyond TimescaleDB | Percentiles don't merge: service and 7-day p95 become overstated upper bounds |
| Toolkit `percentile_agg` (default sketch) | Mergeable | About 2% off at p95 in our measurements |
| **`uddsketch(1000, 0.005)`** (chosen) | Mergeable, within ~0.2% at p50/p95/p99, ~130 bytes per route-minute | Needs the Toolkit; plain TimescaleDB falls back to the old views |

**Revisit when:** the Toolkit stops being available on the images self-hosters use, or a native mergeable percentile lands in Postgres/TimescaleDB.

---

## Decision 7 — Ask Reqly uses fixed query tools, not text-to-SQL

**Context:** Natural-language questions need data the model can't see. Letting it write SQL is the most flexible option, but a read key that ships in the dashboard bundle would then be a SQL console, and generated SQL over percentile sketches and hypertables is easy to get subtly wrong (averaging percentiles, scanning 14 days of raw events).

**Decision:** Nine fixed tools with validated arguments over the same aggregates the dashboard uses, returning rounded numbers. The answer comes with the list of calls and their results, and every number in the answer is looked up in those results; numbers that aren't found are flagged on the dashboard.

**Reason:** The model chooses what to look at, never how to query it, so the worst case is a wrong question, not a wrong or expensive query. Verification catches the remaining failure mode: models occasionally mis-copy digits ("4 778" for 478).

**Tradeoff:** Questions outside the tools (anything not in Reqly's data, like sign-up counts) get "can't answer from the available data" until a tool exists for them. Each question costs a few LLM calls, so it is rate-limited per IP and capped per day.

**Options considered:**

| Option | For | Against |
|---|---|---|
| Text-to-SQL | Answers anything in the schema | A public read key becomes a SQL console; easy to average percentiles or scan raw events |
| **Nine fixed, validated tools + number verification** (chosen) | Worst case is a wrong question, not a wrong or expensive query; every number checked | Questions outside the tools can't be answered |

**Revisit when:** the same kind of question keeps falling outside the tools; the answer is a new tool, not generated SQL.

---

## Decision 8 — Bearer session tokens, not cookies

**Context:** Dashboard sign-in needs a session. The dashboard and the collector usually run on different hosts — on the live demo two `*.onrender.com` services, which browsers treat as different sites because `onrender.com` is on the Public Suffix List.

**Decision:** A random 256-bit session token returned by `/v1/auth/login`, sent as `Authorization: Bearer`, stored by the dashboard in `localStorage`; the collector keeps only its SHA-256 with an expiry.

**Reason:** A cross-site cookie is a third-party cookie, which Safari and Firefox block by default — sign-in would work in one browser and silently fail in another. A bearer header also removes CSRF from the picture.

**Tradeoff:** A token in `localStorage` is readable by any script on the dashboard's origin, so the dashboard must stay free of injected HTML (React escapes everything; nothing uses `dangerouslySetInnerHTML`). Tokens expire after 7 days and a password change ends every session.

**Options considered:**

| Option | For | Against |
|---|---|---|
| Session cookie | HttpOnly, invisible to scripts | Cross-site between two `*.onrender.com` hosts, so blocked as third-party by Safari and Firefox |
| **Bearer token in `localStorage`, hash stored server-side** (chosen) | Works across sites in every browser; no CSRF | Readable by any script on the dashboard origin |

**Revisit when:** dashboard and API are always served from one site (as the all-in-one image already does); an HttpOnly same-site cookie then becomes the better option.

---

## Decision 9 — Projects own services instead of tagging every event

**Context:** Several teams sharing one collector need their own keys and must not see each other's data. The obvious design is a `project_id` column on `request_events` and on every continuous aggregate.

**Decision:** A `project_services` table maps each service to one project. Keys and members are per project; queries keep filtering by service, and the auth layer checks the service's project (from the path, query or body).

**Reason:** No change to the hypertable, the aggregates or any query; existing data moves to the `default` project in one migration, and moving a service between projects moves its whole history instantly. A new service joins the project of the key that sends it first, so teams don't have to register services ahead of time.

**Tradeoff:** A service name is unique across projects — two teams can't both have `api`. Lookups add a query per request, so keys and service ownership are cached for 60 s, which delays a revocation by up to a minute on other instances.

**Options considered:**

| Option | For | Against |
|---|---|---|
| `project_id` column on `request_events` and every aggregate | Ownership in every row | Rewrites the hypertable, all aggregates and every query; moving a service means rewriting history |
| **`project_services` maps each service to one project** (chosen) | No change to telemetry tables; moving a service moves its history instantly | Service names are unique across projects; ownership lookups cached 60 s |

**Revisit when:** two teams need the same service name on one collector.

---

## Decision 10 — Refuse events older than the raw data, unless it's an explicit backfill

**Context:** Raw events are kept 14 days, aggregates 90–180. The late-data refresher rebuilt the aggregates from the oldest late event up to now. A single event older than 14 days (a skewed SDK clock, an exporter flushing late) made it rebuild days whose raw chunks were already gone — from that one event. A test reproduced an hour of 30 requests becoming 1.

**Decision:** Ingest and OTLP refuse events older than 13 days or more than 15 minutes in the future, with the reason in the response. A batch marked `"backfill": true` may import history; the refresher clamps everything else to 13 days.

**Reason:** History import is legitimate (the demo backfills 8 weeks), stragglers are not, and only the sender knows which one it is sending.

**Tradeoff:** A client whose clock is more than 15 minutes ahead loses events until it's fixed, and a backfill must send complete hours, because those hours are rebuilt from exactly what it sends.

**Options considered:**

| Option | For | Against |
|---|---|---|
| Accept any timestamp | No data refused | One stray old event rebuilds aggregate days from a single row |
| Clamp only the refresher | Ingest stays permissive | Old events sit in raw data but never reach the aggregates, silently |
| **Refuse > 13 days or > 15 min ahead unless the batch is a backfill** (chosen) | History import still possible; the reason is in the response | A client with a fast clock loses events until fixed |

**Revisit when:** raw retention changes: `MAX_EVENT_AGE` must stay a day inside it.

---

## Decision 11 — Measure SDK overhead in CI instead of claiming it

**Context:** The README said "zero-overhead SDK". Nothing measured it.

**Decision:** Benchmarks for both SDKs (`bench/`) run the same app with and without Reqly, in-process where the framework allows, with consumer tracking on and the shipper sending throughout, in alternating rounds; a workflow reruns them on every SDK change.

**Reason:** The first run found a Node bug (a flush sent each event arriving during a send as its own batch: one collector request per app request under steady traffic) and Python work that could move off the request path. Overhead went from up to +330 µs to ~5–33 µs per request. Later it caught a 3-4 µs Node regression from compressing batches synchronously on the event loop (fixed in 0.5.2), after the workflow itself was fixed to fail when a benchmark crashes.

**Tradeoff:** Shared CI runners are noisy, so the numbers are only comparable within a run (baseline vs instrumented), and Express is measured over loopback, which makes its p99 unreliable.

**Options considered:**

| Option | For | Against |
|---|---|---|
| Claim low overhead in the README | No work | Unverified; it was wrong (up to +330 µs) |
| **Benchmarks with and without Reqly, rerun on every SDK change** (chosen) | Found real regressions; published numbers are measured | Shared runners are noisy, so only in-run comparisons are meaningful |

**Revisit when:** runner noise hides regressions of the size we care about; then a dedicated or pinned runner.

---

## Decision 12 — LLM cost alerts: median and MAD per route-hour, a dollar floor, and a cause

**Context:** Routes that call LLMs can get expensive overnight: a prompt change that pastes more context, a switch to a bigger model, a client retrying in a loop. Cost per route was visible on the dashboard, but nothing said when it jumped.

**Decision:** The hourly job compares each route's LLM cost with the same weekday-hour over 8 weeks using the median and the median absolute deviation (not the Poisson test, since cost isn't count data). It splits the change into cost per request vs request volume, alerts only when the extra spend clears `LLM_COST_ALERT_MIN_USD` (default $1/hour), and lists which factor rose: requests, share calling a model, tokens per call, price per token, or a different model carrying the cost.

**Reason:** Median and MAD aren't thrown off by one odd hour in the baseline. The dollar floor keeps cheap routes from alerting over cents, and the cause tells you whether to look at a prompt or a client.

**Tradeoff:** Unpriced models count tokens but no cost, so a spike on one isn't alerted. A route needs 3 baseline weekday-hours with traffic before it can alert. And because the floor is absolute, a 10× jump on a $0.05/hour route stays quiet by design.

**Options considered:**

| Option | For | Against |
|---|---|---|
| Poisson test, as for errors | Same code path as error alerts | Cost isn't count data |
| Relative threshold only (e.g. 2× baseline) | Simple | Alerts over cents on cheap routes |
| **Median + MAD per route-hour, a dollar floor, and the factor that rose** (chosen) | Robust to one odd baseline hour; says whether to look at prompts or clients | A big relative jump on a cheap route stays quiet |

**Revisit when:** teams with many cheap routes want relative alerts; then a per-route floor instead of the global `LLM_COST_ALERT_MIN_USD`.

---

## Decision 13 — One OpenAI-compatible client for every LLM provider

**Context:** Reports and Ask Reqly called Groq through Groq's own SDK. Self-hosters asked for OpenAI, OpenRouter and local models (Ollama, vLLM), and Groq retires models.

**Decision:** The collector talks to any OpenAI-compatible chat completions API through the `openai` package: `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`. `GROQ_API_KEY` alone still means Groq, and that key is only ever sent to Groq's URL.

**Reason:** Every provider worth supporting speaks this API, so one client covers them and the agent code didn't change. Keeping the Groq-only setting working meant no existing deployment had to change.

**Tradeoff:** Provider-specific features (Anthropic's native API, reasoning parameters) aren't available, and `max_tokens` is used because it has the widest support, so OpenAI's reasoning models, which want `max_completion_tokens`, aren't a fit.

**Options considered:**

| Option | For | Against |
|---|---|---|
| Groq's own SDK | What was there | One provider, which retires models |
| One SDK per provider | Every provider-specific feature | More code paths in the agent for the same chat completions |
| **One OpenAI-compatible client** (chosen) | OpenAI, Groq, OpenRouter, Ollama, vLLM with three env vars; `GROQ_API_KEY` still works | No provider-specific features; `max_tokens` rules out OpenAI reasoning models |

**Revisit when:** a provider we need doesn't speak the OpenAI API, or reasoning models (`max_completion_tokens`) become the default choice.

---

## Decision 14 — Multi-model LLM cost through zero-sum split rows

**Context:** A request that called two models was stored as the one with the most tokens, carrying all the tokens, so a cheap model's tokens were priced at the expensive one's rate. `llm_usage_1hour` held 90 days of history in that shape, and old SDKs keep sending it.

**Decision:** `request_events` keeps the main model and the totals. For a multi-model request, `llm_usage_splits` gets one row per model with the tokens to move: the other models' tokens off the main one, and each model's own tokens added. They sum to zero per request; cost queries add `llm_usage_splits_1hour` to `llm_usage_1hour`.

**Reason:** Pricing is linear, so the deltas make every model's tokens exact without touching the existing table, the 90-day aggregate or the request counts, and old data and old SDKs simply have no split rows.

**Tradeoff:** Two aggregates to keep aligned (same schedule and retention), and a model's row can briefly carry negative tokens that only make sense next to its split.

**Options considered:**

| Option | For | Against |
|---|---|---|
| Keep pricing everything at the main model | No change | A cheap model's tokens priced at the expensive one's rate |
| Rebuild `llm_usage_1hour` per model | One table | Rewrites 90 days of history; old SDKs still send the old shape |
| **Zero-sum split rows in `llm_usage_splits`** (chosen) | Exact per-model cost with no change to old data or old SDKs | Two aggregates kept aligned; a model row can be negative alone |

**Revisit when:** the old-shape history has aged out of the 90-day aggregate and no supported SDK sends single-model totals; then one per-model table can replace the splits.

---

## Decision 15 — Safe defaults, with a demo mode for the demo

**Context:** A collector started without configuration accepted the public `demo-key`, showed every project to anyone with the dashboard and allowed CORS from anywhere: right for `docker compose up`, wrong for a container someone puts on a VPS.

**Decision:** Without `REQLY_DEMO_MODE=true` the collector refuses to start until both keys are set, `PUBLIC_DASHBOARD` defaults to `false` and CORS to closed. The compose file sets demo mode; the Helm chart sets everything explicitly.

**Reason:** Insecure-by-default is the failure that hurts people who never read the docs; the quickstart keeps working because it's the one place that opts in.

**Tradeoff:** A breaking change for anyone who ran the image with the defaults (shipped in 0.14.0 with an upgrade note), and the public demo now has to set `PUBLIC_DASHBOARD=true` itself.

**Options considered:**

| Option | For | Against |
|---|---|---|
| Open defaults (demo key, public dashboard, CORS `*`) | `docker compose up` just works | Unsafe for anyone who runs the image on a server without reading the docs |
| **Safe defaults; `REQLY_DEMO_MODE` opts into the open setup** (chosen) | Secure unless you ask; the quickstart still works | Breaking change in 0.14.0; the demo sets `PUBLIC_DASHBOARD` itself |

**Revisit when:** never for the defaults.

---

## Decision 16 — Claim each scheduled run in the database, not a lock

**Context:** The scheduler runs inside every collector. Two collectors on one database (a rolling deploy, a second replica by mistake) both ran the hourly checks and the weekly report, and the report is an LLM call.

**Decision:** Each run inserts `(job, slot)` into `scheduled_runs` (the hour, the 5-minute bucket or the week) with `ON CONFLICT DO NOTHING`; only the collector whose insert lands runs it.

**Reason:** An advisory lock only stops runs that overlap: a collector finishing in two seconds and another starting five seconds later (the scheduler allows late starts) would both run. A claim on the slot holds whatever the timing, and doesn't hold a connection for the length of the job.

**Tradeoff:** A run that crashes keeps its claim, so that slot isn't retried (as with one collector). Rate limits and the Ask budget stay per process, so this makes a second collector harmless, not supported.

**Options considered:**

| Option | For | Against |
|---|---|---|
| Postgres advisory lock | Built in | Only stops overlapping runs; two collectors seconds apart both run |
| Leader election | One scheduler at a time | More moving parts for a job that runs hourly |
| **Claim `(job, slot)` with `ON CONFLICT DO NOTHING`** (chosen) | Holds whatever the timing; no connection held for the job | A crashed run keeps its claim and isn't retried |

**Revisit when:** missed runs after crashes matter (e.g. alerts on a crash-looping collector); then a claim that expires.

---

## Decision 17 — Trace ids for correlation, not a trace store

**Context:** An alert says what broke; the next step is a trace in Tempo, Jaeger or Sentry. Reqly has request events, not traces, and storing a trace id on every request would mostly store ids nobody looks up.

**Decision:** The SDKs read `traceparent`, `sentry-trace` or `x-b3-traceid`, only for 4xx/5xx or slow requests; the collector keeps them for those requests (`TRACE_ID_SLOW_MS`), and alerts list up to five of the hour's traces, failed ones first, linked through `TRACE_URL_TEMPLATE`.

**Reason:** The traces worth opening are the failed and slow ones, so that's all that is kept; a fast 200 never pays for parsing a header.

**Tradeoff:** No trace for a request that was fine, and a slow request below the SDK's threshold (`REQLY_TRACE_SLOW_MS`, default 500 ms) has none unless it arrived over OTLP.

**Options considered:**

| Option | For | Against |
|---|---|---|
| Store every request's trace id | Any request can be looked up | Mostly ids nobody opens; header parsing on every fast 200 |
| Store none | Nothing to keep | No way from an alert to the failing trace |
| **Keep ids of failed and slow requests only** (chosen) | The traces worth opening, at almost no cost | No trace for a request that was fine |

**Revisit when:** users need traces of normal requests; OTLP ingest already carries them, so that would be a sampling option, not a default.

---

## What I'd do differently in v2

- **Configurable anomaly threshold per service** — the global z > 4.0 threshold (with count-based error tests and minimum effect sizes) keeps false positives near one every ~20 weeks, but low-volume services need large shifts to clear it. Per-service thresholds or adaptive thresholds based on historical false-positive rates would improve signal quality.
- **Structured logging from the SDK** — currently the SDK uses Python's stdlib `logging` at WARNING level. Structured JSON logs (with service name, event counts, error types) would make SDK health far easier to observe in a log aggregator.
- **Collector connection pooling configuration exposed** — the asyncpg pool min/max sizes are env vars but not documented in the SDK README. Under high ingest volume, pool exhaustion is a silent failure; exposing this more clearly would help operators.
- **Design for several collector instances from the start** — scheduled runs are claimed in Postgres now (Decision 16), but rate limits, the Ask budget and the key and service caches are per process; a shared rate limiter would let the collector scale out.

---

## Explicit non-decisions (deferred to v2)

| Feature | Why deferred |
|---|---|
| Real-time streaming (WebSockets/SSE) | 30–60 s polling is enough for the observability use case; persistent connections add complexity to the collector and ops burden |
| Trace views (span waterfalls) | OTLP spans are reduced to request events; a trace UI is a different product and storage model |
| SAML and SCIM | OIDC single sign-on (added in 0.16) covers most identity providers; users are still provisioned by hand or at first sign-in |

---

<div align="center">

<h3>Tanish Poddar</h3>

<a href="https://tanisheesh.in"><img src="https://img.shields.io/badge/Website-tanisheesh.in-111111?style=flat-square&logo=googlechrome&logoColor=white" alt="Website"></a>
<a href="https://linkedin.com/in/tanisheesh"><img src="https://img.shields.io/badge/LinkedIn-tanisheesh-0A66C2?style=flat-square" alt="LinkedIn"></a>
<a href="https://github.com/tanisheesh"><img src="https://img.shields.io/badge/GitHub-tanisheesh-181717?style=flat-square&logo=github&logoColor=white" alt="GitHub"></a>
<a href="mailto:hi@tanisheesh.in"><img src="https://img.shields.io/badge/Email-hi%40tanisheesh.in-EA4335?style=flat-square&logo=gmail&logoColor=white" alt="Email"></a>

</div>
