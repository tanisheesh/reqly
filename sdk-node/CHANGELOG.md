# Changelog

All notable changes to `reqly-node`.

## 1.0.0 — 2027-01-01

The first stable release. 0.6.0 was tagged but never reached npm, so `reqly-node/edge` below is new here
too.

### Breaking
- Node.js 22 or newer is required (was 20).

### Changed
- Batches of 1,000 events and a queue of 10,000 by default (were 200 and 2,000). The queue is a limit, not
  an allocation: it only fills while the collector is slow or down.

### Fixed
- `instrumentOpenAI`: with `openai` 7.6x, streams started by `client.responses.stream()` reported
  no token usage, because the helper re-parses `create()`'s response into a new stream object. That
  stream is now watched as well (only an iterated stream counts, so nothing counts twice).
- With the collector down and the queue full, dropping the oldest event moved the whole queue on every
  request (9 µs at the old default of 2,000, 38 µs at 10,000). It now costs the same at any queue size.
- `collectorUrl` trailing slashes are trimmed in linear time; edge route normalization stays linear
  on unclosed brackets.

## 0.6.0 — 2026-10-23 (not published; released in 1.0.0)

### Added
- `reqly-node/edge`: `reqlyFetch(handler, options)` for Cloudflare Workers, Vercel, Next.js route
  handlers, Deno, Netlify and Bun. Web APIs only (WebCrypto HMAC for consumer ids, the same as the
  Node SDK's; `CompressionStream` for gzip); each request's event is sent after the response with
  `ctx.waitUntil`, Vercel's request context, or a `waitUntil` option (e.g. Next's `after`). Next.js
  and Remix route segments (`[id]`, `[...slug]`, `$id`) become `{name}`.

## 0.5.2 — 2026-10-19

### Fixed
- Since 0.4.0, batches were gzipped with `gzipSync` on the app's event loop, so every flush
  blocked it: about 3-4 µs more per request on Fastify and Hono in the benchmark. Compression
  now runs on libuv's thread pool, and events are built without object spreads; overhead is
  back to 0.3.2's (Fastify +11.8 µs, Hono +7.2 µs, Express +26 µs per request).

## 0.5.1 — 2026-10-19

### Added
- `traceSlowMs` (`REQLY_TRACE_SLOW_MS`, default 500): requests at least this slow send their
  trace id, to match a collector whose `TRACE_ID_SLOW_MS` is lower.
- Tests showing the `stream()` helpers of the real `openai` and `@anthropic-ai/sdk` clients
  (`finalChatCompletion()`, `finalResponse()`, `finalMessage()`) are counted, once each.

## 0.5.0 — 2026-10-19

### Added
- `instrumentOpenAI(client)` and `instrumentAnthropic(client)`: every call the client makes
  (chat completions, Responses, completions, embeddings; Anthropic messages; streams) adds its
  tokens to the request that made it. The provider's own promise is returned, so `.withResponse()`
  keeps working.
- The trace id of failed (4xx/5xx) and slow (500 ms+) requests, from `traceparent`,
  `sentry-trace` or `x-b3-traceid`, so collector 0.14+ alerts can point at traces.

## 0.4.0 — 2026-10-19

### Added
- A request that calls several LLM models sends each model's tokens (`llm_usage`), so the
  collector (0.13+) prices each at its own rate. `llm_model` and the token totals are still sent,
  for older collectors.
- Batches above 1 KB are gzip-compressed. A collector that can't read gzip (before 0.13) gets the
  batch again as plain JSON, and the client stops compressing.

## 0.3.2 — 2026-10-11

### Fixed
- `await client.shutdown()` could take over 90 s when the collector accepted connections but
  never answered, and a script's natural exit waited the same way. Shutdown now makes one
  attempt per batch, stops at the first failure and takes at most 5 s; the rest is counted in
  `stats.dropped`. A flush in progress stops retrying once shutdown starts.
- A request the client abandoned was recorded with the status the handler had set so far
  (usually 200) in Express, Koa and `reqlyHttp`; it is now 499 (client closed request).
- `maxBatchSize` below 1 made the flush loop forever, sending empty batches. Settings are now
  kept in range: `maxBatchSize` 1-1,000, `maxQueueSize` at least 1, `flushIntervalMs` at least 100.

## 0.3.1 — 2026-10-11

### Changed
- License: **MIT** (was GPL-3.0-only), so the SDK can be used in any app, open or closed.
  The Reqly collector and dashboard are AGPL-3.0. No code changes.

## 0.3.0 — 2026-10-11

### Added
- `reqlyHttp(handler, { routeResolver })`: wraps a plain `(req, res)` handler for node:http or
  a framework without a built-in integration, like the Python SDK's `instrument_wsgi`. Without
  a resolver (or when it throws) requests are `__unmatched__`, never the raw path; errors the
  handler throws or rejects with are recorded with their type and rethrown.
- Verified on Bun: Hono on `Bun.serve` and `reqlyHttp` on Bun's node:http, run in CI.
- `pushOpenapi`: uploads the app's OpenAPI spec once, on the first request, for API drift: the
  spec object (e.g. NestJS `SwaggerModule.createDocument`), a function returning it, or `true`
  to read it from @fastify/swagger. Also `REQLY_PUSH_OPENAPI`.
- Streamed response bodies (no Content-Length: streams, chunked, server-sent events) are
  measured by counting what is written, in Express, Fastify, Koa, NestJS and `reqlyHttp`.
- `stats.observed`: requests seen before sampling; retries get jitter.
- `REQLY_FLUSH_INTERVAL_SECONDS` (the Python SDK's name) is read too.

### Fixed
- Express and Fastify counted any error as an error, so `next(createError(404))` or a 400
  validation error raised the error rate; now, like Koa, NestJS and the Python SDK, only errors
  that end in a 5xx are errors.
- Koa recorded a request before Koa sent a stream body, so its time and size were missing;
  it now records when the response finishes.

## 0.2.0 — 2026-10-10

### Added
- `reqlyKoa()`: Koa 2 and 3 middleware. Routes are @koa/router templates with router
  prefixes; a thrown error is recorded with its status (500 unless it carries one, like
  `ctx.throw(404)`) and, for 5xx, its type.
- `reqlyNest(app)`: NestJS on the Express or Fastify adapter. Routes include the global
  prefix and controller path, Nest's catch-all 404 is `__unmatched__`, and a global
  interceptor records the type of exceptions that become 5xx (HttpExceptions below 500 are
  not errors). No dependency on @nestjs packages or rxjs.

### Changed
- The CommonJS build uses `moduleResolution: bundler` (TypeScript 7 removed `node10`).

## 0.1.2 — 2026-10-11

### Fixed
- Under steady traffic every request caused its own HTTP call to the collector: a flush kept
  sending until the queue was empty, so events arriving during a send went out one per
  batch. A flush now sends what was queued when it started (Express overhead: +330 µs →
  +27 µs per request), and `shutdown()` keeps flushing until the queue is empty.
- Consumer ids are hashed once per distinct value.

## 0.1.1 — 2026-10-10

### Fixed
- Hono: routes registered with `app.all()` were recorded as `__unmatched__`. The route is now
  the handler Hono actually ran; requests that only reached a wildcard middleware are
  `__unmatched__`.
- A Reqly middleware registered twice (or two clients) recorded every request twice; the first
  one that sees a request now owns it.
- Events still queued when the process exits on its own are sent (`beforeExit`, like the Python
  SDK's `atexit`). On signals or `process.exit()`, call `client.shutdown()`.

## 0.1.0 — 2026-10-10

First release.

- Express (4, 5), Fastify (4, 5) and Hono middleware recording route templates, status,
  duration, error type, request/response size, release and environment.
- Consumers from a header or a function, HMAC-SHA256-hashed in the SDK.
- `recordLlmUsage()` / `recordLlmResponse()` for LLM cost per route.
- Batched, bounded, fail-open shipping with retries; ESM and CommonJS builds.

---

<div align="center">

<h3>Tanish Poddar</h3>

<a href="https://tanisheesh.in"><img src="https://img.shields.io/badge/Website-tanisheesh.in-111111?style=flat-square&logo=googlechrome&logoColor=white" alt="Website"></a>
<a href="https://linkedin.com/in/tanisheesh"><img src="https://img.shields.io/badge/LinkedIn-tanisheesh-0A66C2?style=flat-square" alt="LinkedIn"></a>
<a href="https://github.com/tanisheesh"><img src="https://img.shields.io/badge/GitHub-tanisheesh-181717?style=flat-square&logo=github&logoColor=white" alt="GitHub"></a>
<a href="mailto:hi@tanisheesh.in"><img src="https://img.shields.io/badge/Email-hi%40tanisheesh.in-EA4335?style=flat-square&logo=gmail&logoColor=white" alt="Email"></a>

</div>
