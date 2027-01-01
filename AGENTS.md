# Reqly — Agent Development Guidelines

Follow these rules strictly on every file you create or modify in **Reqly**.

---

## 1. File Organization & Architecture

| Path | What it is | Stack |
|---|---|---|
| `collector/` | Ingest + query API, alerting, SLOs, Ask Reqly, MCP server, OTLP/HTTP + OTLP/gRPC receivers | Python · FastAPI · asyncpg · TimescaleDB |
| `collector/migrations/` | Numbered SQL migrations (`NNN_name.sql`), applied in order at startup | SQL |
| `sdk/` | Python SDK and the `reqly` CLI (`pip install reqly`) | Python |
| `sdk-node/` | Node.js SDK, incl. `reqly-node/edge` (`npm install reqly-node`) | TypeScript |
| `dashboard/` | Web UI, and its Docker image (`docker/`) | React · Vite · TypeScript |
| `landing/` | `reqly.tanisheesh.in`: the home page, legal pages and the Zensical docs site under `/docs/` | HTML · CSS · Markdown |
| `deploy/` | Helm chart, all-in-one image, one-click deploy files | Helm · Docker |
| `e2e/` | SDKs → collector → TimescaleDB → API end-to-end tests | pytest |
| `load_generator/`, `bench/` | Demo traffic and the SDK overhead benchmark | Python |
| `action.yml` | The `tanisheesh/reqly@v1` GitHub Action (deploy markers, OpenAPI upload) | Bash |

- **File naming:**
  - TypeScript/JavaScript (dashboard, Node SDK, tests): ALWAYS `kebab-case` (`site-footer.tsx`, `use-metrics.ts`, `llm-clients.ts`).
  - Python: ALWAYS `snake_case` modules, functions and variables; `PascalCase` classes.
- **File size limit:** keep files focused and **under 300 lines**. When approaching 300 lines, split into cohesive modules (a package with `__init__` re-exports in Python, a barrel file in TypeScript).
- **Layered separation (collector):** routers in `collector/app/routers/` stay thin: validate input → check access → call the domain package (`alerts/`, `slo/`, `ask/`, `otlp/`, `users/`, `projects/`, …) → return. SQL lives in the domain packages and `db/`, never in routers.
- **Layered separation (dashboard):**
  - `src/api/` — the only place with HTTP calls (`http.ts` holds `callJSON`).
  - `src/hooks/` — reusable React Query hooks.
  - `src/components/ui/` — domain-free primitives (`Card`, `PanelError`, `Segmented`, form styles). No data fetching inside `ui/`.
  - `src/components/features/` — panels and controls composed from `ui/`.
  - `src/pages/` — screens.
- **Reusability (Rule of Two):** extract any repeated UI pattern, helper or query used twice into a shared module. Prefer props composition over boolean flag explosion.
- **Schema changes:** add a new migration file; never edit one that has shipped.

---

## 2. Code Style & Strictness

- **No dead code or debug clutter:** no unused imports, commented-out blocks, stray `print` / `console.log`.
- **Named exports at definition:** `export function foo()`; `export default` only where a tool requires it.
- **Control flow & async:** `async/await`, no raw `.then()` chains (except where the original promise must be returned unchanged, with a comment saying so). Early returns and lookup objects over sprawling `switch` blocks. The collector is async all the way down (asyncpg, `httpx.AsyncClient`); never block the event loop.
- **Strict equality:** always `===` / `!==`.
- **Type safety:** TypeScript strict mode with no unused locals or parameters. NEVER use `@ts-ignore`, `@ts-expect-error` or `@ts-nocheck`; avoid `any` (use `unknown` + narrowing). Python: type hints on public functions; `ruff check` and `mypy` must pass.
- **Error handling:** let pure helpers raise descriptive errors; catch explicitly at API, I/O, LLM and UI boundaries. NEVER leave an empty `except:` / `catch {}`. Errors returned to clients are short, deliberate messages (`{"detail": "..."}`), never exception text or stack traces.
- **SDKs never break the host app:** recording, batching and shipping must never raise into the user's request path. The Node SDK has zero runtime dependencies and the Python SDK only `httpx`; adding one needs a very good reason.
- **Logging:** pass user-controlled values through `log_safe()` (`collector/app/logs.py`) before logging them.

---

## 3. UI Craft & Anti-AI-Slop Rules

- **Banned clichés:**
  - No purple/indigo/pink gradients, neon glows or rainbow badge spam.
  - No emoji-prefixed UI headings, hype copy or fake numbers: an illustration of metrics is labelled as an example, never "live".
  - No dead buttons or `window.alert()`.
- **Design discipline:** stick to the dashboard's tokens (one cyan accent `#06b6d4`, slate neutrals, `1px` borders), the shared chart theme (`components/ui/chart-theme.ts`) and `tabular-nums` on metrics.
- **Mandatory 4 states:** every async panel handles **Loading** (skeleton), **Empty** (with the next step to take), **Error** (`PanelError` / `ErrorLine` with retry) and **Populated**. Opt-in panels (SLOs, consumers, LLM cost, API surface) stay hidden while empty or on a 404, but still show other errors.
- **Standard footer & core pages:**
  - Dashboard and website footers: `© <year> | Tanish Poddar — crafted with ❤` (`Tanish Poddar` → `https://tanisheesh.in`), a live status from the collector's `/v1/ready` (5 s timeout; `Checking status...`, `All Systems Functional`, or `System Degraded`, never hardcoded green, linking to the check), Privacy, Terms, `♥ Sponsor`, Buy Me a Coffee and API Docs.
  - The website serves a real `404.html` with status 404; the dashboard has an error boundary.
- **Website (`landing/`):** keeps one `<h1>`, the canonical/OG/Twitter tags and JSON-LD in the served HTML, and `robots.txt`, `sitemap.xml`, `llms.txt`, `404.html` built by `landing/build.sh`. Scripts and styles live in files (`home.js`, `home-*.css`, `pages/pages.js`), so the CSP in `landing/vercel.json` needs no inline scripts outside `/docs/`. A new third-party origin needs a CSP update and a line in the privacy page.
- **Dashboard indexing:** `noindex` meta, `robots.txt` disallowing everything, and `X-Robots-Tag` from every server that serves it.
- **Accessibility & responsiveness:** semantic HTML, visible `focus-visible` rings, WCAG AA contrast (no `text-slate-500` or darker for text on the dark background), no horizontal scroll at `375px` and `1280px`. See `ACCESSIBILITY.md`.

---

## 4. Security & Service Contract Rules

- **Boundary validation:** every request body, query and path parameter goes through a Pydantic model or an explicit check before it reaches SQL or business logic. SQL is always parameterised (`$1`, `$2`), never string-formatted with input.
- **Auth + ownership:** endpoints declare their access (read / ingest / admin, session or `X-Reqly-Key`) and check that the service belongs to one of the caller's projects, failing closed with `401` (unknown key) / `403` (wrong scope or project). See `landing/docs/reference/http-api.md`.
- **Limits:** keep body caps (`body_limit.py`, 16 MB; gzip 32 MB decompressed), per-key/IP rate limits (`rate_limit.py`) and batch sizes in place for every new ingest path.
- **Security headers:** the collector adds nosniff, `DENY` framing, a referrer and a permissions policy to every response (`security_headers.py`) and a strict CSP to the dashboard it serves; the dashboard image does the same (`dashboard/docker/serve-config.mjs`). Keep FastAPI's `/docs` outside the CSP.
- **Health & API docs:** `GET /v1/health` (liveness) and `GET /v1/ready` (readiness, `503` without the database) stay unauthenticated, uncached and secret-free. FastAPI's `/docs` and `/openapi.json` are the interactive API reference: keep route tags, summaries, response models and `api_docs.py` security accurate, and update `landing/docs/reference/http-api.md` when routes change.
- **Secrets:** never commit `.env*`; document new settings in `.env.example` and `landing/docs/self-hosting/configuration.md`. Never expose a server key through `VITE_*` (the dashboard's read key is public by design only when the dashboard is public). Never log keys, tokens, cookies or passwords; store only hashes of API keys, sessions and one-time codes.
- **Outbound requests & SSRF:** alert webhooks and OIDC calls use timeouts; new outbound URLs must be HTTPS (or local in development) and validated against SSRF.
- **LLM (Ask Reqly, weekly report, MCP):** the model only reaches data through read-only query tools scoped to the caller's projects; output is capped (`max_tokens`), timed out, and numbers not found in tool results are flagged. Keep it that way.

---

## 5. Testing & Verification

- **No work is complete without tests:**
  - Pure helpers → unit tests (happy path + empty/boundary cases).
  - New endpoints → tests for `200`/`4xx` and access checks (DB tests skip cleanly without TimescaleDB).
  - Bugfixes → a regression test first.
  - Dashboard and website changes → `vitest` where logic changed, and the Playwright + `@axe-core/playwright` suites at `375px` and `1280px` with zero console errors (a CSP violation counts).
- **Never bypass checks:** never delete tests, add skips, or loosen ruff/mypy/TypeScript/oxlint rules to get CI green.

### Verification Commands (Run Before Finishing)

```bash
ruff check collector sdk e2e load_generator bench   # lint (Python)
(cd collector && mypy) && (cd sdk && mypy)           # typecheck (Python)
(cd dashboard && pnpm install --frozen-lockfile && pnpm run lint && pnpm test && pnpm run build && pnpm run test:e2e)
(cd landing && pnpm install --frozen-lockfile && sh build.sh && pnpm run test:e2e)
(cd collector && pip install -e ".[dev]" && pytest tests)     # needs TimescaleDB for the DB tests
(cd sdk && pip install -e ".[dev]" && pytest tests)
(cd sdk-node && pnpm install --frozen-lockfile && pnpm test)  # builds, then node --test
helm lint deploy/helm/reqly
pytest e2e                                           # collector + SDKs installed, Node SDK built
```

If the `coderabbit` CLI is installed, optionally review your changes before opening a PR:

```bash
coderabbit review --agent --uncommitted   # or --base main --gate major
```

---

## 6. Git & Commit Rules

- **Atomic commits:** `<emoji> [#issue] [scope:] <present tense lowercase message>` (see `CONTRIBUTING.md`), authored as Tanish Poddar only: no `Co-authored-by` / `Signed-off-by` trailers and no tool attribution.
- **PRs:** PR titles follow the commit format because squash merges use the title as the commit on `main`; fill the PR template and ship docs, `.env.example` and tests in the same PR.
- **Versions:** two numbers, starting at 1.0 (`1.1` for a feature or fix, `2.0` for a breaking change). npm and Helm need three, so there the same version ends in `.0`.
- **Releases:** bump versions and the `CHANGELOG.md` section before tagging `collector-v*`, `sdk-v*` or `node-v*` (see `docs/DEPLOY.md`).
- **Licensing:** SDKs (`sdk/`, `sdk-node/`) are MIT, everything else AGPL-3.0; keep new code inside the matching boundary.
- **Safety:** never force-push or `git reset --hard` on `main`; record any production rollback SHA and reason in a commit or PR.

---

<div align="center">

<h3>Tanish Poddar</h3>

<a href="https://tanisheesh.in"><img src="https://img.shields.io/badge/Website-tanisheesh.in-111111?style=flat-square&logo=googlechrome&logoColor=white" alt="Website"></a>
<a href="https://linkedin.com/in/tanisheesh"><img src="https://img.shields.io/badge/LinkedIn-tanisheesh-0A66C2?style=flat-square" alt="LinkedIn"></a>
<a href="https://github.com/tanisheesh"><img src="https://img.shields.io/badge/GitHub-tanisheesh-181717?style=flat-square&logo=github&logoColor=white" alt="GitHub"></a>
<a href="mailto:hi@tanisheesh.in"><img src="https://img.shields.io/badge/Email-hi%40tanisheesh.in-EA4335?style=flat-square&logo=gmail&logoColor=white" alt="Email"></a>

</div>
