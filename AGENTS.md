# Reqly — Agent Development Guidelines

Follow these rules strictly on every file you create or modify in **Reqly**.

---

## 1. Repository Map & Architecture

| Path | What it is | Stack |
|---|---|---|
| `collector/` | Ingest + query API, alerting, SLOs, Ask Reqly, MCP server, OTLP/HTTP + OTLP/gRPC receivers | Python · FastAPI · asyncpg · TimescaleDB |
| `collector/migrations/` | Numbered SQL migrations (`NNN_name.sql`), applied in order at startup | SQL |
| `sdk/` | Python SDK and the `reqly` CLI (`pip install reqly`) | Python |
| `sdk-node/` | Node.js SDK, incl. `reqly-node/edge` (`npm install reqly-node`) | TypeScript |
| `dashboard/` | Web UI | React · Vite · TypeScript |
| `landing/` | `reqly.tanisheesh.in`: `index.html` + the Zensical docs site under `/docs/` | HTML · Markdown |
| `deploy/` | Helm chart, all-in-one image, one-click deploy files | Helm · Docker |
| `e2e/` | SDKs → collector → TimescaleDB → API end-to-end tests | pytest |
| `action.yml` | The `tanisheesh/reqly@v1` GitHub Action (deploy markers, OpenAPI upload) | Bash |

- **File naming:**
  - Python: `snake_case` modules, functions and variables; `PascalCase` classes.
  - Dashboard: `PascalCase.tsx` for components and pages (`components/`, `pages/`), `camelCase.ts` for hooks (`useMetrics.ts`) and helpers (`format.ts`).
  - Node SDK: `kebab-case.ts`.
- **File size:** keep new files focused and under 300 lines; split a module before it grows past that.
- **Layering (collector):** routers in `collector/app/routers/` stay thin: validate input → check access → call the domain package (`alerts/`, `slo/`, `ask/`, `otlp/`, `users/`, …) → return. SQL lives in the domain packages and `db/`, never in routers.
- **Layering (dashboard):** HTTP calls only in `src/api/`; reusable data hooks in `src/hooks/`; presentational pieces in `src/components/`; screens in `src/pages/`.
- **Reusability (Rule of Two):** extract any repeated UI pattern, helper or query used twice into a shared module.
- **Schema changes:** add a new migration file; never edit one that has shipped.

---

## 2. Code Style & Strictness

- **No dead code or debug clutter:** no unused imports, commented-out blocks, stray `print` / `console.log`.
- **Python:** type hints on public functions; `ruff check` and `mypy` must pass. Async all the way down in the collector (asyncpg, `httpx.AsyncClient`); never block the event loop.
- **TypeScript:** strict mode, no unused locals or parameters, `===` / `!==` only. NEVER use `@ts-ignore`, `@ts-expect-error` or `@ts-nocheck`; avoid `any` (use `unknown` + narrowing).
- **Error handling:** catch explicitly at API, I/O, LLM and UI boundaries; NEVER leave an empty `except:` / `catch {}`. Errors returned to clients are short, deliberate messages (`{"detail": "..."}`), never exception text or stack traces.
- **SDKs never break the host app:** recording, batching and shipping must never raise into the user's request path. The Node SDK has zero runtime dependencies and the Python SDK only `httpx`; adding one needs a very good reason.
- **Logging:** pass user-controlled values through `log_safe()` (`collector/app/logs.py`) before logging them.

---

## 3. UI Craft & Anti-AI-Slop Rules

- **Banned clichés:** no purple/pink gradients, neon glows, emoji UI headings, hype copy, fake numbers, dead buttons or `window.alert()`.
- **Design discipline:** stick to the dashboard's CSS variables (one cyan accent `#06b6d4`, neutrals, `1px` borders) and `tabular-nums` on metrics.
- **Mandatory 4 states:** every async panel handles **Loading**, **Empty** (with the next step to take), **Error** (with retry) and **Populated**.
- **Landing (`landing/index.html`):** keeps one `<h1>`, the canonical/OG/Twitter tags and JSON-LD in the served HTML, the footer (`© <year> | Tanish Poddar — crafted with ❤`, live demo status from the demo collector's `/v1/health`, Privacy, Terms, Sponsor, Buy Me a Coffee), and `robots.txt`, `sitemap.xml`, `llms.txt`, `404.html` built by `landing/build.sh`.
- **Accessibility & responsiveness:** semantic HTML, visible `focus-visible` rings, WCAG AA contrast, no horizontal scroll at `375px` and `1280px`. See `ACCESSIBILITY.md`.

---

## 4. Security & Service Contract Rules

- **Boundary validation:** every request body, query and path parameter goes through a Pydantic model or an explicit check before it reaches SQL or business logic. SQL is always parameterised (`$1`, `$2`), never string-formatted with input.
- **Auth + ownership:** endpoints declare their access (read / ingest / admin, session or `X-Reqly-Key`) and check that the service belongs to one of the caller's projects, failing closed with `401` (unknown key) / `403` (wrong scope or project). See `landing/docs/reference/http-api.md`.
- **Limits:** keep body caps (`body_limit.py`, 16 MB, gzip 32 MB decompressed), per-key/IP rate limits (`rate_limit.py`) and batch sizes in place for every new ingest path.
- **Health & API docs:** `GET /v1/health` (liveness) and `GET /v1/ready` (readiness, `503` without the database) stay unauthenticated and secret-free. FastAPI's `/docs` and `/openapi.json` are the interactive API reference; keep route summaries and response models accurate, and update `landing/docs/reference/http-api.md` when routes change.
- **Secrets:** never commit `.env*`; document new settings in `.env.example` and `landing/docs/self-hosting/configuration.md`. Never log keys, tokens, cookies or passwords; store only hashes of API keys, sessions and one-time codes.
- **Outbound requests:** alert webhooks and OIDC calls use timeouts; new outbound URLs must be HTTPS (or local in development) and validated against SSRF.
- **LLM (Ask Reqly, weekly report):** the model only reaches data through read-only query tools scoped to the caller's projects; output is capped (`max_tokens`), timed out and numbers not found in tool results are flagged. Keep it that way.

---

## 5. Testing & Verification

- **No work is complete without tests:** pure helpers → unit tests (happy path + empty/boundary cases); new endpoints → tests for `200`/`4xx` and access checks (DB tests skip cleanly without TimescaleDB); bugfixes → a regression test first; dashboard changes → `vitest` tests where logic changed, and a check at `375px` and `1280px`.
- **Never bypass checks:** never delete tests, add skips, or loosen ruff/mypy/TypeScript rules to get CI green.

### Verification Commands (Run Before Finishing)

```bash
ruff check collector sdk e2e                       # lint (Python)
(cd collector && mypy) && (cd sdk && mypy)         # typecheck (Python)
(cd dashboard && pnpm install --frozen-lockfile && pnpm run lint && pnpm test && pnpm run build)
(cd collector && pip install -e ".[dev]" && pytest tests)     # needs TimescaleDB for the DB tests
(cd sdk && pip install -e ".[dev]" && pytest tests)
(cd sdk-node && pnpm install --frozen-lockfile && pnpm test)  # builds, then node --test
helm lint deploy/helm/reqly
pytest e2e                                         # collector + SDKs installed, Node SDK built
```

If the `coderabbit` CLI is installed, optionally review your changes before opening a PR:

```bash
coderabbit review --agent --uncommitted   # or --base main
```

---

## 6. Git & Commit Rules

- **Atomic commits:** `<emoji> [#issue] [scope:] <present tense lowercase message>` (see `CONTRIBUTING.md`), authored as Tanish Poddar only: no `Co-authored-by` / `Signed-off-by` trailers and no tool attribution.
- **PRs:** PR titles follow the commit format because squash merges use the title as the commit on `main`; fill the PR template and ship docs, `.env.example` and tests in the same PR.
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
