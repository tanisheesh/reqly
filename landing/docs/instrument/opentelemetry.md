---
title: "OpenTelemetry traces over OTLP"
description: "Point any OpenTelemetry exporter at Reqly over OTLP/HTTP or gRPC and get per-route latency, error rates and alerts for Go, Java, .NET and other languages."
---

# OpenTelemetry

Reqly's collector accepts OpenTelemetry traces over OTLP/HTTP and OTLP/gRPC. Any app that uses, or can add, OpenTelemetry instrumentation gets the same per-route metrics, alerts and reports as one using a Reqly SDK.

```
Your app + OpenTelemetry SDK  ──OTLP/HTTP──►  POST /otlp/v1/traces  ──►  Reqly collector
                              ──OTLP/gRPC──►  port 4317            ──►
```

## Configure the exporter

Every official OpenTelemetry SDK reads the same environment variables:

```bash
OTEL_EXPORTER_OTLP_ENDPOINT=https://<your-collector>/otlp   # exporters append /v1/traces
OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf                   # or http/json; for gRPC see below
OTEL_EXPORTER_OTLP_HEADERS=x-reqly-key=<your ingest key>
OTEL_SERVICE_NAME=checkout-api
OTEL_RESOURCE_ATTRIBUTES=service.version=<git sha>,deployment.environment.name=prod
```

### OTLP/gRPC

Collector 1.0+ also takes OTLP/gRPC on port 4317, the exporter default in .NET, Java and Go:

```bash
OTEL_EXPORTER_OTLP_ENDPOINT=https://<your-collector>:4317   # no /otlp path for gRPC
OTEL_EXPORTER_OTLP_PROTOCOL=grpc
OTEL_EXPORTER_OTLP_HEADERS=x-reqly-key=<your ingest key>
```

Same key, same checks and limits as OTLP/HTTP; gzip compression works. The collector speaks
plaintext gRPC on 4317: on a network you don't trust, put TLS in front of it (an ingress or load
balancer with HTTP/2 to the backend) and use `https://`. For a quick local test, `http://localhost:4317`.

The port is on in the Docker image and the Helm chart (`OTLP_GRPC_PORT`, `0` turns it off). Running
the collector from source, set `OTLP_GRPC_PORT=4317` yourself.

Reqly only needs traces. If your setup also exports metrics or logs, point those elsewhere or turn them off (`OTEL_METRICS_EXPORTER=none`, `OTEL_LOGS_EXPORTER=none`).

| Resource attribute | Becomes in Reqly |
|---|---|
| `service.name` | service |
| `service.version` | release (deploy markers and deploy-aware alerts) |
| `deployment.environment.name` (or legacy `deployment.environment`) | environment |
| `k8s.pod.name` / `host.name` | host |

## Per-language setup

=== "Node.js"

    Express, Fastify, Koa, NestJS and Hono, through the auto-instrumentations. Verified against Reqly.

    ```bash
    npm install @opentelemetry/auto-instrumentations-node @opentelemetry/sdk-node
    NODE_OPTIONS="--require @opentelemetry/auto-instrumentations-node/register" node app.js
    ```

    A runnable example is in [`examples/otel/express`](https://github.com/tanisheesh/reqly/tree/main/examples/otel/express). For Express, Fastify, Hono, Koa and NestJS there is also the native [Node SDK](node.md): one middleware line, plus consumer tracking that OTLP doesn't carry.

=== "Python"

    Any framework with an OpenTelemetry instrumentation. Verified with FastAPI.

    ```bash
    pip install opentelemetry-distro opentelemetry-exporter-otlp
    opentelemetry-bootstrap -a install
    opentelemetry-instrument python app.py
    ```

    The native [Python SDK](python.md) is lighter and needs no OpenTelemetry setup.

=== "Java"

    Spring Boot, Quarkus, Micronaut and others, with the Java agent:

    ```bash
    java -javaagent:opentelemetry-javaagent.jar -jar app.jar
    ```

=== ".NET"

    The OTLP exporter defaults to gRPC: point it at port 4317 ([OTLP/gRPC](#otlpgrpc)), or set
    `OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf` and use the `/otlp` endpoint.

=== "Go"

    Use the HTTP exporter (`go.opentelemetry.io/otel/exporters/otlp/otlptrace/otlptracehttp`), or the gRPC one (`otlptracegrpc`) on port 4317, and an HTTP instrumentation that records the route, for example `otelhttp` with `otelhttp.WithRouteTag`, or your router's OpenTelemetry middleware.

Java, .NET and Go follow the same OTLP spec but haven't been run against Reqly yet. Reports are welcome. OTLP/gRPC is tested with the Python exporter.

## What gets recorded

Reqly is API-level monitoring, not a tracing backend. From each export it keeps only **server spans that describe an HTTP request**. Client calls, database spans, internal spans and non-HTTP servers (gRPC, messaging) are skipped by design.

| Reqly field | From the span |
|---|---|
| method | `http.request.method` (legacy: `http.method`) |
| route | `http.route`, or `__unmatched__` if there isn't one |
| status code | `http.response.status_code` (legacy: `http.status_code`). A span with error status and no response counts as 500 |
| duration | span end − span start |
| error | status ≥ 500, or span status ERROR |
| error type | `error.type`, else the `exception.type` of the span's first exception event |
| body sizes | `http.request.body.size` / `http.response.body.size` |
| LLM model and tokens | GenAI spans under the request, per model (see below) |
| trace id | the span's trace id, kept for 4xx/5xx and slow requests (`TRACE_ID_SLOW_MS`), so [alerts](../features/alerts.md#traces) can point at the trace |
| [API consumer](../features/consumers.md) | `reqly.consumer_id`, else `enduser.id`, HMAC-hashed by the collector with `REQLY_CONSUMER_SALT`. Without that salt the attribute is ignored, so a raw user id or email is never stored |

!!! warning "The route matters"
    Reqly groups by route template (`/users/:id`), never by raw URL. If your instrumentation doesn't set `http.route`, every request lands in `__unmatched__`. Check your framework's instrumentation docs for how to turn on route reporting.

### LLM calls

If your app's LLM calls are instrumented with the OpenTelemetry **GenAI conventions** (OpenLLMetry, OpenInference, or the official `opentelemetry-instrumentation-openai` and similar), Reqly reads `gen_ai.usage.input_tokens` / `gen_ai.usage.output_tokens` (or the older `prompt_tokens` / `completion_tokens`) and the model (`gen_ai.response.model`, else `gen_ai.request.model`) from those spans. It adds them to the HTTP request they ran under, each model priced at its own rate when a request called several, so [LLM cost per route](../features/llm-cost.md) and [LLM cost alerts](../features/alerts.md#llm-cost-alerts) work without a Reqly SDK.

A call is matched to its request by walking up its parent spans within the same export. An exporter normally sends a request and its child spans together; a call whose request isn't in the same export is not counted.

Each span gets a deterministic event id derived from its trace and span id. When an exporter retries a failed export, the duplicates are dropped instead of counted twice.

## Limits and responses

- Content types: `application/x-protobuf` and `application/json`; `Content-Encoding: gzip` is supported.
- Request body ≤ 8 MB (≤ 32 MB decompressed); ≤ 10,000 HTTP server spans per request.
- Same ingest key and rate limit as `/v1/ingest`. A [project key](../self-hosting/access.md) with the `ingest` scope works too.
- Spans older than 13 days or more than 15 minutes in the future are refused.
- Spans that look like HTTP server spans but can't be used (no status code, negative duration, …) are reported back to the exporter as `partial_success.rejected_spans` with a short reason. The rest of the batch is stored.
