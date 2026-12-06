# Using Reqly

Reference for integrating with **Reqly**: the Python and Node.js SDKs, OpenTelemetry, the `reqly` CLI and GitHub Action, and the collector's HTTP API. The full guides live on the [documentation site](https://reqly.tanisheesh.in/docs/); this page is the one-screen summary. Running the collector itself is covered in [SETUP.md](SETUP.md) and [DEPLOY.md](DEPLOY.md).

---

## 1. Installation / Entrypoint

```bash
pip install reqly          # Python SDK + the `reqly` CLI (FastAPI, Flask, Django, Starlette, Litestar, any WSGI/ASGI app)
npm install reqly-node     # Node.js SDK (Express, Fastify, Hono, Koa, NestJS; reqly-node/edge for Workers, Vercel, Next.js)
```

- **Base URL:** your collector, e.g. `http://localhost:8000` (the SDKs' default) or `https://reqly.example.com`.
- **OpenTelemetry:** no SDK needed. OTLP/HTTP to `POST /otlp/v1/traces`, or OTLP/gRPC on port `4317`.
- **Reverse proxies:** access logs to `POST /v1/ingest/logs` (Caddy, Traefik, Nginx, Envoy).

---

## 2. Authentication

| Caller | How |
|---|---|
| Sending data: SDKs, OTLP/HTTP, proxy logs, deploy markers (CLI, GitHub Action) | `X-Reqly-Key: <key>` header with the ingest key (`REQLY_INGEST_KEY`) or a project key (`rqk_…`) with the `ingest` scope. The read key and read-only keys are refused with `401` |
| Reading: scripts, dashboards, `/mcp` | `X-Reqly-Key` with the read key (while `PUBLIC_DASHBOARD=true`) or a key with the `read` scope, or a session |
| OTLP/gRPC | `x-reqly-key` metadata (`OTEL_EXPORTER_OTLP_HEADERS=x-reqly-key=<key>`) |
| Dashboard users | `Authorization: Bearer <token>` from `POST /v1/auth/login` (username + password) or OIDC single sign-on |

`401` means an unknown or missing key, and on ingest also a key without the `ingest` scope; `403` means a valid key without the right scope or project for a read or admin endpoint. See [Projects, keys & sign-in](https://reqly.tanisheesh.in/docs/self-hosting/access/).

---

## 3. Commands / SDK Methods / API Endpoints

| Command / Endpoint / Method | Inputs / Flags | Defaults & Constraints | Output / Status |
|---|---|---|---|
| `reqly.instrument(app, ...)` (Python) | `service_name`, `collector_url`, `api_key`, … (see §7) | Detects the framework; batches in the background, never raises into a request | — |
| `reqlyExpress(opts)`, `reqlyFastify(opts)`, … (Node) | `serviceName`, `collectorUrl`, `apiKey`, … (see §7) | One middleware/plugin per framework | — |
| `reqly deploy` | `--service`, `--release`, `--environment`, `--at` | Release from `--release`, `REQLY_RELEASE`, then CI variables (`GITHUB_SHA`, `RENDER_GIT_COMMIT`, …) | exit `0`, non-zero on failure |
| `reqly openapi push` | `--service`, spec path, `--base-path` | JSON or YAML, OpenAPI 3 / Swagger 2 | exit `0` |
| `reqly ping` | — | Checks the collector and the key | exit `0` |
| `uses: tanisheesh/reqly@v1` | `collector-url`, `api-key`, `service`, `release`, `environment`, `openapi-spec`, `base-path`, `deploy-marker` | `release` defaults to `${{ github.sha }}` | fails the step on a refused request |
| `POST /v1/ingest` | `{service_name, release?, environment?, events[]}` | ≤ 1,000 events per call, plain or gzipped JSON, each event validated on its own | `200 {"accepted", "rejected", "reasons"?}` |
| `POST /v1/deployments` | `{service_name, release, environment?, deployed_at?}` | `deployed_at` defaults to now, up to 400 days back; idempotent | `200` |
| `GET /v1/metrics/summary` | `service_name`, `window` (`1h`·`6h`·`24h`·`7d`), `route?`, `environment?` | Read access | `200` JSON |
| `POST /v1/ask` | `{service_name, question}` | 5/min per IP, `ASK_DAILY_LIMIT` per day | `200` answer + the queries it ran |
| `POST /mcp` | MCP (Streamable HTTP) | Read access; the Ask Reqly tools for Claude Code, Cursor and other MCP clients | MCP JSON-RPC |
| `GET /v1/health` · `GET /v1/ready` | — | No auth; `/v1/ready` is `503` without the database | `{"status": "ok"}` · `{"status": "ready"}` |

Every endpoint, with its access level: [HTTP API](https://reqly.tanisheesh.in/docs/reference/http-api/). Each running collector also serves interactive docs at `/docs`.

---

## 4. End-to-End Examples

### Instrument a FastAPI app

```python
import reqly
from fastapi import FastAPI

app = FastAPI()
reqly.instrument(app, service_name="checkout-api", collector_url="https://reqly.example.com", api_key="<ingest key>")
```

### Instrument an Express app

```js
import express from "express";
import { reqlyExpress } from "reqly-node";

const app = express();
const reqly = reqlyExpress({ serviceName: "checkout-api", collectorUrl: "https://reqly.example.com", apiKey: process.env.REQLY_API_KEY });
app.use(reqly);               // before your routes
app.use(reqly.errorHandler);  // optional, after your routes
```

### Mark a deploy from CI

```bash
curl -X POST https://reqly.example.com/v1/deployments \
  -H "X-Reqly-Key: $REQLY_API_KEY" -H "Content-Type: application/json" \
  -d '{"service_name": "checkout-api", "release": "v42", "environment": "production"}'
```

### Send OpenTelemetry traces

```bash
export OTEL_EXPORTER_OTLP_PROTOCOL="grpc"
export OTEL_EXPORTER_OTLP_ENDPOINT="http://<collector>:4317"
export OTEL_EXPORTER_OTLP_HEADERS="x-reqly-key=<ingest key>"
```

---

## 5. Rate Limits, Pagination & Quotas

- **Ingest rate limit:** 600 requests/min per project key (`RATE_LIMIT_PER_MINUTE`), 6,000 for the shared `REQLY_INGEST_KEY`, under a 6,000/min cap per client IP; `429` when exceeded.
- **Other limits:** Ask Reqly 5/min per IP plus `ASK_DAILY_LIMIT` per day; generating a weekly report 5/min; sign-in 10/min per IP.
- **Payloads:** request bodies over 16 MB are refused with `413` (chunked bodies included); gzip bodies are capped at 32 MB decompressed. OTLP traces (HTTP and gRPC) are capped at 8 MiB. Batches: ≤ 1,000 events (`/v1/ingest`), ≤ 5,000 log lines (`/v1/ingest/logs`).
- **Retries:** ingest is deduplicated on `(timestamp, event_id)`, so resending a batch never double-counts.

---

## 6. Error Reference

Errors are JSON: `{"detail": "..."}`, except `429`, which is `{"error": "Rate limit exceeded: ..."}`.

| Code | Meaning | How to Fix |
|---|---|---|
| `400` / `415` | A gzip body that doesn't decompress, or an unsupported `Content-Encoding` | Resend as plain JSON |
| `401` | Missing or unknown key / session; on ingest, also a key without the `ingest` scope | Check `X-Reqly-Key` (and its scope) or sign in again |
| `403` | Valid key without the right scope, or a service in another project | Use a key with the right scope for that project |
| `413` | Body over 16 MB (32 MB decompressed; 8 MiB for OTLP traces) | Send smaller batches |
| `422` | Invalid batch envelope (e.g. missing `service_name`, > 1,000 events) | Fix the payload; don't retry as is |
| `429` | Rate limit exceeded | Back off and retry |
| `408` / `5xx` | Transient: collector restarting, proxy error | Retry with exponential backoff |

---

## 7. Configuration Reference

Python and Node.js SDK options and the environment variables they read. Node uses camelCase names (`serviceName`, `sampleRate`, …) and `flushIntervalMs` in milliseconds. `reqly-node/edge` reads only `REQLY_SERVICE_NAME`, `REQLY_COLLECTOR_URL`, `REQLY_API_KEY`, `REQLY_RELEASE`, `REQLY_ENVIRONMENT` and `REQLY_CONSUMER_SALT`; pass everything else as options ([edge docs](https://reqly.tanisheesh.in/docs/instrument/edge/)).

| Option (Python) | Env Var | Default | Description |
|---|---|---|---|
| `service_name` | `REQLY_SERVICE_NAME` | script name (Python) / `npm_package_name` (Node) | The service the events belong to |
| `collector_url` | `REQLY_COLLECTOR_URL` | `http://localhost:8000` | Where to send events |
| `api_key` | `REQLY_API_KEY` | none | Ingest key or project key with the `ingest` scope |
| `release` | `REQLY_RELEASE`, then CI variables | auto-detected | Release the events came from |
| `environment` | `REQLY_ENVIRONMENT` | none | e.g. `production`, `staging` |
| `sample_rate` | `REQLY_SAMPLE_RATE` | `1.0` | Share of requests recorded |
| `flush_interval_seconds` (Node: `flushIntervalMs`) | `REQLY_FLUSH_INTERVAL_SECONDS` or `REQLY_FLUSH_INTERVAL_MS` | `5.0` s / `5000` ms | How often batches are sent (a full batch goes at once) |
| `max_batch_size` | `REQLY_MAX_BATCH_SIZE` | `1000` | Events per batch (1–1,000) |
| `max_queue_size` | `REQLY_MAX_QUEUE_SIZE` | `10000` | Events held in memory; when full, the oldest are dropped and counted |
| `ignore_routes` | `REQLY_IGNORE_ROUTES` | `/health,/metrics` | Routes never recorded |
| `consumer_header` | `REQLY_CONSUMER_HEADER` | none | Header identifying the caller, e.g. `X-API-Key` (hashed with `consumer_salt`) |
| `push_openapi` | `REQLY_PUSH_OPENAPI` | `False` | Upload the app's OpenAPI spec for drift detection |
| `trace_slow_ms` | `REQLY_TRACE_SLOW_MS` | `500` | Requests at least this slow send their trace id (4xx/5xx always do) |

Collector settings (keys, retention, alert channels, OIDC, LLM provider): [Configuration](https://reqly.tanisheesh.in/docs/self-hosting/configuration/).

---

<div align="center">

<h3>Tanish Poddar</h3>

<a href="https://tanisheesh.in"><img src="https://img.shields.io/badge/Website-tanisheesh.in-111111?style=flat-square&logo=googlechrome&logoColor=white" alt="Website"></a>
<a href="https://linkedin.com/in/tanisheesh"><img src="https://img.shields.io/badge/LinkedIn-tanisheesh-0A66C2?style=flat-square" alt="LinkedIn"></a>
<a href="https://github.com/tanisheesh"><img src="https://img.shields.io/badge/GitHub-tanisheesh-181717?style=flat-square&logo=github&logoColor=white" alt="GitHub"></a>
<a href="mailto:hi@tanisheesh.in"><img src="https://img.shields.io/badge/Email-hi%40tanisheesh.in-EA4335?style=flat-square&logo=gmail&logoColor=white" alt="Email"></a>

</div>
