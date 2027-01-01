# Changelog

All notable changes to the `reqly` Python SDK.

## 1.0 — 2027-01-01

The first stable release. 0.8.0 was tagged but never reached PyPI, so the `reqly` command below is new here
too. Versions have two numbers from now on.

### Breaking
- Python 3.11 or newer is required: 3.9 and 3.10 have reached end of life. pip keeps installing 0.7.1 there.

### Added
- Python 3.15 is tested and supported.

### Changed
- Batches of 1,000 events and a queue of 10,000 by default (were 200 and 2,000). The queue is a limit, not
  an allocation: it only fills while the collector is slow or down.

### Fixed
- An instrumented LLM stream behaves like the provider's own: `next()` and `anext()` work on it, closing
  one `for` loop leaves the stream open, and a stream left early through `close()` or its `with` block
  counts the usage it saw before the request ends. An Anthropic helper stream stopped early still
  counts its final message.
- `reqly`: a refused request names each bad field (`422 deployed_at: Input should be a valid datetime`)
  instead of printing the raw list, an error body that isn't a JSON object no longer crashes the
  command, and `reqly ping` fails when the collector's answer (a 429 or a 5xx) says nothing about the
  key, where it used to report the key as accepted.

## 0.8.0 — 2026-10-23 (not published; released in 1.0)

### Added
- The `reqly` command: `reqly deploy` records a deploy marker (release from `--release`,
  `REQLY_RELEASE` or the CI variables), `reqly openapi push` uploads a spec, `reqly ping` checks the
  collector and the key. Needs collector 0.15+ for deploy markers.
- The PyPI page shows the current README (LLM client instrumentation, trace ids, the CLI).

## 0.7.1 — 2026-10-19

### Fixed
- `instrument_openai` / `instrument_anthropic` now also count the `stream()` helpers
  (`client.messages.stream(...)`, `client.chat.completions.stream(...)`,
  `client.responses.stream(...)`), sync and async, however the stream is read; OpenAI's chat
  helper is counted once, not again through the `create()` it calls.

### Added
- `trace_slow_ms` (`REQLY_TRACE_SLOW_MS`, default 500): requests at least this slow send their
  trace id, to match a collector whose `TRACE_ID_SLOW_MS` is lower.

## 0.7.0 — 2026-10-19

### Added
- `reqly.instrument_openai(client)` and `reqly.instrument_anthropic(client)`: every call the client
  makes (chat completions, Responses, completions, embeddings; Anthropic messages; sync, async and
  streams) adds its tokens to the request that made it. Only that client object is patched.
- The trace id of failed (4xx/5xx) and slow (500 ms+) requests, from `traceparent`,
  `sentry-trace` or `x-b3-traceid`, so collector 0.14+ alerts can point at traces.

## 0.6.0 — 2026-10-19

### Added
- A request that calls several LLM models sends each model's tokens (`llm_usage`), so the
  collector (0.13+) prices each at its own rate. `llm_model` and the token totals are still sent,
  for older collectors.
- Batches above 1 KB are gzip-compressed. A collector that can't read gzip (before 0.13) gets the
  batch again as plain JSON, and the SDK stops compressing.

### Changed
- `LLMUsage.summary()` / the `llm` value passed to `ReqlyClient.record_request()` may carry a
  fourth item, the per-model breakdown; a 3-tuple is still accepted.

## 0.5.6 — 2026-10-11

### Added
- `push_openapi` takes the spec itself, as a dict or a function returning one, so Flask, Django
  (`REQLY = {"push_openapi": ...}`) and any `instrument_wsgi` / `instrument_asgi` app can upload
  it, like the Node SDK's `pushOpenapi`. `True` still uses FastAPI's and Litestar's own spec.

### Deprecated
- `capture_request_body` never did anything; it now logs that it is ignored, from every entry
  point, and will be removed. Reqly doesn't record request bodies.

## 0.5.5 — 2026-10-11

### Fixed
- Exit could take 20-50 s when the collector was down or unresponsive: the flush at shutdown
  retried every queued batch with backoff. It now makes one attempt per batch, stops at the
  first failure and takes at most 5 s; what's left is counted in `dropped_events`.
- A request the client abandoned (or the server cancelled) before the app answered was recorded
  as a 500 error; it is now 499 (client closed request) and not an error.
- Out-of-range settings no longer break shipping: `max_batch_size` is kept within 1-1,000 (the
  collector rejects larger batches whole), `max_queue_size` at least 1, and
  `flush_interval_seconds` at least 0.1 (0 made the flush thread spin a CPU core).
- The OpenAPI upload URL escapes the service name.

## 0.5.4 — 2026-10-11

### Changed
- License: **MIT** (was GPL-3.0-or-later), so the SDK can be used in any app, open or closed.
  The Reqly collector and dashboard are AGPL-3.0. No code changes.

## 0.5.3 — 2026-10-11

### Fixed
- Under heavy traffic events could be dropped: the flush thread only woke every
  `flush_interval_seconds`, so above ~400 requests/s per process the 2,000-event queue filled
  between flushes. A full batch now ships right away (whole batches only; the remainder waits
  for the interval).

### Added
- `REQLY_FLUSH_INTERVAL_MS` (the Node SDK's name) is read when `REQLY_FLUSH_INTERVAL_SECONDS`
  isn't set, so one environment configures both SDKs.

## 0.5.2 — 2026-10-11

### Changed
- About half the per-request overhead (FastAPI +34 → +13 µs, Flask +63 → +33 µs; see
  `bench/README.md`): event ids and ISO timestamps are made on the flush thread instead of in
  the request, consumer ids are hashed once per distinct value, and request headers are read
  lazily (`RequestInfo.headers` is now a read-only mapping that looks headers up on demand;
  iterating it still lists them all).

## 0.5.1 — 2026-10-10

### Fixed
- A `route_resolver` that raised (with `instrument_asgi()`) propagated the exception into the
  app after the response was sent. It now counts as "no route" (`__unmatched__`), and recording
  in the ASGI and Flask integrations is guarded like the rest of the SDK: nothing in it can
  raise into a request.

## 0.5.0 — 2026-10-10

### Added
- **Consumers:** `consumer_header="X-API-Key"` (or `REQLY_CONSUMER_HEADER`) or
  `consumer=callable` identifies the caller of each request. Ids are HMAC-SHA256-hashed
  with `consumer_salt` (`REQLY_CONSUMER_SALT`) in the SDK, so raw keys never leave the app;
  `hash_consumer=False` sends them as they are (e.g. tenant names).
- **LLM usage:** `reqly.record_llm_usage(model, input_tokens, output_tokens)` inside a
  request handler, or `reqly.record_llm_response(response)` with an OpenAI- or
  Anthropic-style response. The collector (0.8.0+) turns it into cost per route.
- **Any WSGI / ASGI app:** `reqly.instrument_wsgi(app, route_resolver=...)` and
  `reqly.instrument_asgi(app, route_resolver=...)` return the wrapped app, for frameworks
  without a dedicated integration (Bottle, Pyramid, Falcon, ...).
- Django: `REQLY` settings accept the consumer options.

## 0.4.0 — 2026-10-10

### Added
- `push_openapi=True` (or `REQLY_PUSH_OPENAPI=true`): FastAPI and Litestar apps upload
  their OpenAPI spec to the collector on the first request (once per process, on a
  background thread, failures only logged). Collector 0.7.0+ compares it with the traffic
  and shows undocumented, unused and deprecated-but-used endpoints.

## 0.3.0 — 2026-10-10

### Added
- **Django** (incl. Django REST Framework and Django Ninja): add
  `reqly.integrations.django.ReqlyMiddleware` to `MIDDLEWARE`, optional `REQLY = {...}`
  settings. Sync- and async-capable. Routes are normalized to the `{param}` style used by
  the other integrations (`users/<int:pk>/` and `^users/(?P<pk>[^/.]+)/$` → `/users/{pk}/`).
- **Litestar**: `reqly.instrument(app)`; the route comes from Litestar's `path_template`.
- Extras: `reqly[django]`, `reqly[litestar]`, `reqly[starlette]`.

### Fixed
- Plain **Starlette** apps recorded every request as `__unmatched__` (only FastAPI puts the
  matched route in the ASGI scope on older Starlette versions). Routes are now resolved,
  including inside `Mount`.
- Routes inside mounted sub-apps (FastAPI `app.mount()`, Starlette `Mount`) were recorded
  without the mount prefix (`/items/{id}` instead of `/api/items/{id}`).
- Subclasses of app classes (`class App(FastAPI)`) are detected by framework, and a repeat
  `instrument()` call is recognized without setting attributes on the app (Litestar apps
  use `__slots__`).

## 0.2.0 — 2026-10-09

First release since 0.1.4: also contains the fixes prepared as 0.1.5, which was never
published to PyPI.

### Added
- `release` and `environment` options (`REQLY_RELEASE` / `REQLY_ENVIRONMENT`). `release` is
  auto-detected from common CI/hosting variables (`GITHUB_SHA`, `RENDER_GIT_COMMIT`,
  `VERCEL_GIT_COMMIT_SHA`, …) and sent once per batch. Needs collector 0.3.0 to be stored;
  older collectors ignore it.
- `request_bytes` / `response_bytes` on every event. FastAPI counts the actual ASGI body
  messages (works for streaming); Flask reports `Content-Length` (`None` when streamed).

### Fixed
- Batches are now retried on `408`, `429` and any `5xx` response instead of being
  dropped on the first server error. Other `4xx` responses are still dropped immediately.
- Pre-fork servers (gunicorn `--preload`, uWSGI without lazy-apps): forked workers now
  restart the flush thread and open their own HTTP connections. Previously their events
  queued forever and were never shipped.
- Calling `reqly.instrument()` twice on the same app no longer adds a second middleware
  and double-counts every request; the existing client is returned.
- `REQLY_IGNORE_ROUTES` tolerates whitespace and empty entries (`"/health, /metrics"`).

### Changed
- The SDK version is read from package metadata in one place. A source checkout that
  was never installed reports `0.0.0+unknown` instead of a stale hardcoded number.
- Clarified the sampling docs: with `sample_rate < 1.0`, dashboard request counts show
  the sampled volume (the collector does not scale them back up).

## 0.1.4

- Last release before this changelog was started.

---

<div align="center">

<h3>Tanish Poddar</h3>

<a href="https://tanisheesh.in"><img src="https://img.shields.io/badge/Website-tanisheesh.in-111111?style=flat-square&logo=googlechrome&logoColor=white" alt="Website"></a>
<a href="https://linkedin.com/in/tanisheesh"><img src="https://img.shields.io/badge/LinkedIn-tanisheesh-0A66C2?style=flat-square" alt="LinkedIn"></a>
<a href="https://github.com/tanisheesh"><img src="https://img.shields.io/badge/GitHub-tanisheesh-181717?style=flat-square&logo=github&logoColor=white" alt="GitHub"></a>
<a href="mailto:hi@tanisheesh.in"><img src="https://img.shields.io/badge/Email-hi%40tanisheesh.in-EA4335?style=flat-square&logo=gmail&logoColor=white" alt="Email"></a>

</div>
