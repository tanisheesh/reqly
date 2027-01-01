import { readFileSync } from "node:fs";

import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page, type Route } from "@playwright/test";

// Every page of the built site: build.sh lists them in the sitemap.
const SITEMAP = readFileSync("public/sitemap.xml", "utf-8");
const ROUTES = [...SITEMAP.matchAll(/<loc>https:\/\/reqly\.tanisheesh\.in([^<]*)<\/loc>/g)].map(([, path]) => path ?? "/");
const READY_URL = "https://reqly-eventflow-collector.onrender.com/v1/ready";

type DemoState = "ready" | "degraded" | "offline";

// Nothing leaves the machine: the demo's readiness check answers as `demo` says, and every other
// third-party request (fonts, badges) gets an empty 200, so the result never depends on the network.
async function stubNetwork(page: Page, demo: DemoState = "ready"): Promise<void> {
  await page.route(READY_URL, (route: Route) => {
    if (demo === "offline") return route.abort("connectionrefused");
    const ready = demo === "ready";
    return route.fulfill({
      status: ready ? 200 : 503,
      contentType: "application/json",
      body: JSON.stringify(ready ? { status: "ready", database: "ok" } : { status: "unavailable", database: "unreachable" }),
    });
  });
  await page.route(
    (url) => url.hostname !== "127.0.0.1" && url.href !== READY_URL,
    (route: Route) => route.fulfill({ status: 200, body: "" }),
  );
}

for (const route of ROUTES) {
  test(`${route} renders without errors, overflow or serious a11y violations`, async ({ page }) => {
    const consoleErrors: string[] = [];
    const pageErrors: string[] = [];
    const serverErrors: string[] = [];
    page.on("response", (res) => {
      if (res.status() >= 500) serverErrors.push(`${res.status()} ${res.url()}`);
    });
    page.on("console", (msg) => {
      if (msg.type() === "error") consoleErrors.push(msg.text());
    });
    page.on("pageerror", (err) => pageErrors.push(err.message));
    await stubNetwork(page);

    const response = await page.goto(route, { waitUntil: "load" });
    expect(response?.status()).toBeLessThan(400);
    await expect(page.locator("h1")).toHaveCount(1);

    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
    expect(overflow, "horizontal scroll").toBe(false);

    const a11y = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
    const severe = a11y.violations
      .filter((v) => v.impact === "critical" || v.impact === "serious")
      .map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(", ")}`);
    expect(severe).toEqual([]);

    // A CSP violation is logged as a console error, so this also proves the policy fits the page.
    expect(consoleErrors).toEqual([]);
    expect(pageErrors).toEqual([]);
    expect(serverErrors).toEqual([]);
  });
}

test("every page has its own title, a full description, its canonical URL, a social card and valid structured data", async ({ request }) => {
  const titles = new Set<string>();
  for (const route of ROUTES) {
    const html = await (await request.get(route)).text();
    const title = /<title>([^<]+)<\/title>/.exec(html)?.[1] ?? "";
    expect(title.length, `${route} title`).toBeGreaterThan(10);
    expect(title.length, `${route} title`).toBeLessThanOrEqual(65);
    titles.add(title);
    const description = /<meta name="description" content="([^"]+)"/.exec(html)?.[1] ?? "";
    expect(description.length, `${route} description`).toBeGreaterThan(120);
    expect(html, route).toMatch(new RegExp(`<link rel="canonical" href="https://reqly\\.tanisheesh\\.in${route}"`));
    expect(html, route).toContain('property="og:image" content="https://reqly.tanisheesh.in/og-image.png"');
    for (const [, json] of html.matchAll(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/g)) {
      expect(() => JSON.parse(json ?? "") as unknown, `${route} JSON-LD`).not.toThrow();
    }
  }
  expect(titles.size).toBe(ROUTES.length);
});

test("pages send a content security policy: strict on the site, inline scripts only in the docs", async ({ request }) => {
  const home = (await request.get("/")).headers()["content-security-policy"];
  expect(home).toContain("script-src 'self';");
  expect(home).toContain("connect-src 'self' https://reqly-eventflow-collector.onrender.com;");
  expect(home).toContain("frame-ancestors 'none'");
  const docs = (await request.get("/docs/")).headers()["content-security-policy"];
  expect(docs).toContain("script-src 'self' 'unsafe-inline';");
  expect(docs).toContain("https://fonts.gstatic.com");
});

test("robots.txt allows crawlers and links the sitemap; sitemap.xml lists the site", async ({ request }) => {
  const robots = await request.get("/robots.txt");
  expect(robots.status()).toBe(200);
  const text = await robots.text();
  expect(text).not.toMatch(/^Disallow:\s*\/\s*$/m);
  expect(text).toContain("GPTBot");
  expect(text).toContain("Sitemap: https://reqly.tanisheesh.in/sitemap.xml");

  const sitemap = await request.get("/sitemap.xml");
  expect(sitemap.status()).toBe(200);
  const xml = await sitemap.text();
  for (const path of ["/", "/privacy/", "/terms/", "/docs/"]) {
    expect(xml).toContain(`<loc>https://reqly.tanisheesh.in${path}</loc>`);
  }
});

test("unknown pages are a real 404, and the 404 page is not indexed", async ({ request }) => {
  const missing = await request.get("/definitely-not-a-page-404-check/");
  expect(missing.status()).toBe(404);
  expect(await missing.text()).toMatch(/<meta name="robots" content="noindex/);
});

test("llms.txt is served", async ({ request }) => {
  const res = await request.get("/llms.txt");
  expect(res.status()).toBe(200);
  expect(await res.text()).toMatch(/^# Reqly/);
});

test("the homepage has a canonical URL and a working 1200x630 social card", async ({ page, request }) => {
  await stubNetwork(page);
  await page.goto("/");
  await expect(page.locator('link[rel="canonical"]')).toHaveAttribute("href", "https://reqly.tanisheesh.in/");
  await expect(page.locator('meta[name="twitter:card"]')).toHaveAttribute("content", "summary_large_image");
  await expect(page.locator('meta[property="og:image:width"]')).toHaveAttribute("content", "1200");
  await expect(page.locator('meta[property="og:image:height"]')).toHaveAttribute("content", "630");

  const ogImage = await page.locator('meta[property="og:image"]').getAttribute("content");
  expect(ogImage).toBeTruthy();
  const image = await request.get(new URL(ogImage ?? "").pathname);
  expect(image.status()).toBe(200);
  expect(image.headers()["content-type"]).toContain("image/png");
});

test("the footer has the year, author, legal and support links", async ({ page }) => {
  await stubNetwork(page);
  await page.goto("/");
  const footer = page.locator("footer");
  await expect(footer).toContainText(String(new Date().getFullYear()));
  await expect(footer).toContainText("crafted with");
  for (const href of [
    "https://tanisheesh.in",
    "https://github.com/sponsors/tanisheesh",
    "https://buymeacoffee.com/tanisheesh",
    "/privacy/",
    "/terms/",
  ]) {
    await expect(footer.locator(`a[href^="${href}"]`).first()).toBeVisible();
  }
});

const STATUS_TEXT: Record<DemoState, string> = {
  ready: "All Systems Functional",
  degraded: "System Degraded",
  offline: "System Degraded",
};

for (const demo of Object.keys(STATUS_TEXT) as DemoState[]) {
  test(`the footer shows the demo as ${demo} from its readiness check`, async ({ page }) => {
    await stubNetwork(page, demo);
    await page.goto("/");
    const status = page.locator("#demo-status");
    await expect(status).toContainText(STATUS_TEXT[demo]);
    await expect(status).toHaveAttribute("href", READY_URL);
  });
}
