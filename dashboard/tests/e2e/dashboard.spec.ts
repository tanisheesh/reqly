import { AxeBuilder } from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

import { stubCollector } from "./collector-stub";

function watchErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on("console", (msg) => {
    // The deliberate 404s (no spec, no report yet) are answers, not page errors.
    if (msg.type() === "error" && !msg.text().includes("404")) errors.push(msg.text());
  });
  page.on("pageerror", (err) => errors.push(err.message));
  return errors;
}

async function expectAccessible(page: Page): Promise<void> {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  expect(overflow, "horizontal scroll").toBe(false);
  const a11y = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  const severe = a11y.violations
    .filter((v) => v.impact === "critical" || v.impact === "serious")
    .map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(", ")}`);
  expect(severe).toEqual([]);
}

test("the service picker renders cleanly before a service is chosen", async ({ page }) => {
  const errors = watchErrors(page);
  await stubCollector(page);
  await page.goto("/");
  await expect(page.getByText("No service selected")).toBeVisible();
  await expectAccessible(page);
  expect(errors).toEqual([]);
});

test("a service's metrics render without errors, overflow or serious a11y violations", async ({ page }) => {
  const errors = watchErrors(page);
  await stubCollector(page);
  await page.goto("/");
  await page.getByLabel("Service", { exact: true }).selectOption("checkout-api");
  await expect(page.getByText("Requests / min")).toBeVisible();
  await expect(page.getByText("124")).toBeVisible();
  await expect(page.getByRole("cell", { name: "/orders" }).first()).toBeVisible();
  await expectAccessible(page);
  expect(errors).toEqual([]);
});

test("the footer has the year, author, legal and support links and the live status", async ({ page }) => {
  await stubCollector(page);
  await page.goto("/");
  const footer = page.locator("footer");
  await expect(footer).toContainText(String(new Date().getFullYear()));
  await expect(footer).toContainText("crafted with");
  for (const href of [
    "https://tanisheesh.in",
    "https://github.com/sponsors/tanisheesh",
    "https://buymeacoffee.com/tanisheesh",
    "https://reqly.tanisheesh.in/privacy/",
    "https://reqly.tanisheesh.in/terms/",
  ]) {
    await expect(footer.locator(`a[href^="${href}"]`).first()).toBeVisible();
  }
  await expect(footer).toContainText("All Systems Functional");
});

test("the footer says System Degraded when the collector isn't ready", async ({ page }) => {
  await stubCollector(page, "down");
  await page.goto("/");
  await expect(page.locator("footer")).toContainText("System Degraded");
});

test("the dashboard asks search engines not to index it", async ({ page, request }) => {
  await stubCollector(page);
  await page.goto("/");
  await expect(page.locator('meta[name="robots"]')).toHaveAttribute("content", /noindex/);
  const robots = await request.get("/robots.txt");
  expect(await robots.text()).toMatch(/^Disallow: \/$/m);
});

test("a failed metrics load says why and retries on request", async ({ page }) => {
  await stubCollector(page);
  let calls = 0;
  await page.route("http://localhost:8000/v1/metrics/summary**", (route) => {
    calls += 1;
    return route.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ detail: "database unavailable" }) });
  });
  await page.goto("/");
  await page.getByLabel("Service", { exact: true }).selectOption("checkout-api");
  const alert = page.getByRole("alert");
  await expect(alert).toContainText("database unavailable", { timeout: 15_000 });
  const before = calls;
  await alert.getByRole("button", { name: "Retry" }).click();
  await expect.poll(() => calls).toBeGreaterThan(before);
});

test("a collector that can't give its auth settings is an error with a retry, not a public dashboard", async ({ page }) => {
  await stubCollector(page);
  let calls = 0;
  await page.route("http://localhost:8000/v1/auth/config", (route) => {
    calls += 1;
    return route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ detail: "database unavailable" }) });
  });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Reqly can't reach its collector" })).toBeVisible({ timeout: 20_000 });
  const alert = page.getByRole("alert");
  await expect(alert).toContainText("database unavailable");
  await expectAccessible(page);
  const before = calls;
  await alert.getByRole("button", { name: "Retry" }).click();
  await expect.poll(() => calls).toBeGreaterThan(before);
});
