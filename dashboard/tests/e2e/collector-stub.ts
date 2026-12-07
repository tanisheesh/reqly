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
export type Answer = [RegExp, number, Body];

/** Data for the opt-in panels (consumers, LLM cost) and a release, in the collector's real
 * shapes: these panels only render with data, and their tables are the widest on a phone. */
export const OPT_IN_DATA: Answer[] = [
  [/\/consumers/, 200, {
    service_name: "checkout-api", window: "7d", requests: 37, requests_with_consumer: 20, consumers: 2,
    top: ["ce7f0ca9f8165b05", "ff46583821c811e3"].map((consumer_id) => ({
      consumer_id, requests: 10, share_of_requests: 0.27027, errors: 0, error_rate: 0, routes: 1, p95_ms: 0.74, last_seen: iso(5),
    })),
  }],
  [/\/llm-usage/, 200, {
    service_name: "checkout-api", window: "7d",
    totals: { requests: 37, llm_requests: 7, input_tokens: 2900, output_tokens: 780, cost_usd: 0.029135 },
    routes: [
      { route: "/claude", requests: 2, llm_requests: 2, input_tokens: 2400, output_tokens: 680, cost_usd: 0.029,
        models: [{ model: "claude-opus-4-7", priced_as: "claude-opus-4-7", llm_requests: 2, input_tokens: 2400, output_tokens: 680, cost_usd: 0.029 }],
        cost_per_1k_requests: 14.5, tokens_per_llm_request: 1540 },
      { route: "/chat", requests: 5, llm_requests: 5, input_tokens: 500, output_tokens: 100, cost_usd: 0.000135,
        models: [{ model: "gpt-4o-mini", priced_as: "gpt-4o-mini", llm_requests: 5, input_tokens: 500, output_tokens: 100, cost_usd: 0.000135 }],
        cost_per_1k_requests: 0.027, tokens_per_llm_request: 120 },
    ],
    daily: [{ day: iso(60), cost_usd: 0.029135 }], unpriced_models: [], prices_as_of: "2026-12",
  }],
  [/\/releases$/, 200, { releases: [{
    release: "v2", first_seen_at: iso(20), last_seen_at: iso(1), environments: ["production"], request_count: 712, error_rate: 0.017, p95_ms: 210,
  }] }],
];

/** Answers the dashboard's requests to the collector, so tests never touch a network. */
export async function stubCollector(page: Page, state: CollectorState = "up", overrides: Answer[] = []): Promise<void> {
  const answers: Answer[] = [
    ...overrides, // first match wins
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
