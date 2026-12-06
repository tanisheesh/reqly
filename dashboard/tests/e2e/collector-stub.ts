import type { Page, Route } from "@playwright/test";

// The dashboard's built-in collector address (VITE_COLLECTOR_URL's default).
const COLLECTOR = "http://localhost:8000";
const now = Date.now();
const iso = (minutesAgo: number) => new Date(now - minutesAgo * 60_000).toISOString();

const SUMMARY = {
  service_name: "checkout-api",
  route: null,
  window: "1h",
  latency: [30, 25, 20, 15, 10, 5].map((m, i) => ({
    bucket: iso(m), request_count: 120 + i, p50_ms: 40 + i, p95_ms: 180 + i * 5, p99_ms: 320 + i * 7,
  })),
  error_rate: [30, 25, 20, 15, 10, 5].map((m, i) => ({
    bucket: iso(m), request_count: 120 + i, error_count: i, error_rate: i / (120 + i),
  })),
  status_distribution: [{ status_code: 200, count: 700 }, { status_code: 500, count: 12 }],
  top_routes: [
    { route: "/orders", request_count: 420, p95_ms: 210, error_rate: 0.012 },
    { route: "/users/{id}", request_count: 290, p95_ms: 95, error_rate: 0 },
  ],
  request_rate: { requests_per_minute: 124 },
  releases: [{ release: "v2", first_seen_at: iso(20) }],
};

type Body = unknown;
export type CollectorState = "up" | "down";

/** Answers the dashboard's requests to the collector, so tests never touch a network. */
export async function stubCollector(page: Page, state: CollectorState = "up"): Promise<void> {
  const answers: [RegExp, number, Body][] = [
    [/\/v1\/auth\/config$/, 200, { public_dashboard: true, login: false, sso: null }],
    [/\/v1\/ready$/, state === "up" ? 200 : 503, { status: state === "up" ? "ready" : "unavailable" }],
    [/\/v1\/services$/, 200, { services: ["checkout-api"] }],
    [/\/routes$/, 200, { routes: ["/orders", "/users/{id}"] }],
    [/\/environments$/, 200, { environments: [] }],
    [/\/v1\/metrics\/summary/, 200, SUMMARY],
    [/\/releases$/, 200, { releases: [] }],
    [/\/v1\/alerts/, 200, { alerts: [] }],
    [/\/v1\/slos/, 200, { slos: [] }],
    [/\/openapi\/drift$/, 404, { detail: "no spec uploaded" }],
    [/\/consumers/, 200, { requests: 0, requests_with_consumer: 0, consumers: 0, top: [] }],
    [/\/llm-usage/, 200, { totals: { llm_requests: 0, cost_usd: 0 }, routes: [], models: [], unpriced_models: [] }],
    [/\/v1\/insights\/latest/, 404, { detail: "no report yet" }],
    [/\/v1\/projects$/, 404, { detail: "not found" }],
  ];
  await page.route(`${COLLECTOR}/**`, (route: Route) => {
    const path = new URL(route.request().url()).pathname;
    const match = answers.find(([pattern]) => pattern.test(path));
    const [status, body] = match ? [match[1], match[2]] : [404, { detail: "not stubbed" }];
    return route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
  });
}
