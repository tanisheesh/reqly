# SDK overhead

How much time does instrumenting an app with Reqly add to each request?

| SDK | Framework | Added per request (p50) |
|---|---|---|
| Python | FastAPI | ~24 µs |
| Python | Starlette | ~23 µs |
| Python | Flask | ~51 µs |
| Node | Fastify | ~12 µs |
| Node | Hono | ~6 µs |
| Node | Express | ~25 µs |

For scale: one round trip over a local network is usually 100–500 µs, and a typical API
endpoint that touches a database takes milliseconds. Numbers are for reqly 1.0 and
reqly-node 1.0.0, January 2027, on a Windows 11 laptop (Ryzen 5 5625U; Python 3.14 and 3.15,
Node 26): the median of nine Python and five Node runs, 10,000–20,000 requests per variant.

The [benchmark workflow](../.github/workflows/bench.yml) reruns them on GitHub's Linux runners on every
SDK change (results in each run's summary). Its latest run measured 24 µs on FastAPI, 23 µs on
Starlette, 48 µs on Flask, 3 µs on Fastify and Hono, and 8 µs on Express.

Earlier releases were listed here at 13–33 µs for Python, from another day and Python version on that
laptop. The code is not slower: run back to back, reqly 0.7.1 and 1.0 measure the same within noise.
Compare two versions only when they ran together.

## How it is measured

- **The SDK's own cost, not the network's.** Apps are called directly — ASGI apps through
  their ASGI callable, Flask through WSGI, Fastify with `inject`, Hono with `app.request` —
  so the numbers aren't buried in socket noise. Express has no in-process driver and is
  measured over loopback HTTP with a keep-alive connection, which makes its p99 noisy.
- **Same app, with and without Reqly**, a small JSON endpoint with a path parameter.
- **Realistic SDK settings:** consumer tracking on (`X-API-Key`, hashed), and the background
  shipper sending to a local stand-in collector during the whole run, so its share of CPU
  (and, in Python, the GIL) is in the numbers. Every recorded event is accounted for at the
  end (recorded = shipped, none dropped).
- **Alternating rounds:** baseline and instrumented runs take turns, so drift in the machine
  (turbo, other processes) hits both.

Read the "added" columns, not the absolute ones: the absolute latency is the framework's.

## Run it

```bash
# Python (from the repo root, with the SDK's dev dependencies)
pip install -e "./sdk[dev]"
python bench/python_overhead.py --requests 20000 --json python-overhead.json

# Node
cd sdk-node && pnpm install --frozen-lockfile && pnpm run build
node scripts/bench.mjs --requests 20000 --json node-overhead.json
```

## What made it fast

The first run of this benchmark found two problems, fixed in Python SDK 0.5.2 and
reqly-node 0.1.2:

- **Node: one HTTP call per request.** A flush kept sending until the queue was empty, so
  events arriving during a send each went out as a one-event batch — under steady traffic,
  a request to the collector for every request served (Express measured +330 µs per
  request before the fix and +27 µs after, and a collector would have rate-limited the
  app). A flush now sends what was queued when it started.
- **Work moved off the request path:** event ids and ISO timestamps are made on the flush
  thread, consumer ids are hashed once per distinct value (cached), and request headers are
  read lazily — one lookup for the consumer header instead of copying all of them. Python
  overhead dropped by about half (FastAPI +34 → +13 µs, Flask +63 → +33 µs).

---

<div align="center">

<h3>Tanish Poddar</h3>

<a href="https://tanisheesh.in"><img src="https://img.shields.io/badge/Website-tanisheesh.in-111111?style=flat-square&logo=googlechrome&logoColor=white" alt="Website"></a>
<a href="https://linkedin.com/in/tanisheesh"><img src="https://img.shields.io/badge/LinkedIn-tanisheesh-0A66C2?style=flat-square" alt="LinkedIn"></a>
<a href="https://github.com/tanisheesh"><img src="https://img.shields.io/badge/GitHub-tanisheesh-181717?style=flat-square&logo=github&logoColor=white" alt="GitHub"></a>
<a href="mailto:hi@tanisheesh.in"><img src="https://img.shields.io/badge/Email-hi%40tanisheesh.in-EA4335?style=flat-square&logo=gmail&logoColor=white" alt="Email"></a>

</div>
