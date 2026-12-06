import { describe, expect, it } from "vitest";

import { collectorOrigin, contentSecurityPolicy, serveConfig } from "./serve-config.mjs";

describe("collectorOrigin", () => {
  it("keeps only the origin of an http(s) URL", () => {
    expect(collectorOrigin("https://reqly.example.com/base/path?x=1")).toBe("https://reqly.example.com");
    expect(collectorOrigin("http://localhost:8000")).toBe("http://localhost:8000");
  });

  it("rejects anything else", () => {
    expect(collectorOrigin("")).toBeNull();
    expect(collectorOrigin("not a url")).toBeNull();
    expect(collectorOrigin("javascript:alert(1)")).toBeNull();
  });
});

describe("contentSecurityPolicy", () => {
  it("lets the page call its own origin and the collector, nothing else", () => {
    const csp = contentSecurityPolicy("https://collector.example.com/");
    expect(csp).toContain("connect-src 'self' https://collector.example.com;");
    expect(csp).toContain("script-src 'self';");
    expect(csp).toContain("frame-ancestors 'none'");
  });

  it("falls back to same-origin when the collector URL is missing or invalid", () => {
    expect(contentSecurityPolicy(undefined)).toContain("connect-src 'self';");
    expect(contentSecurityPolicy("ftp://x")).toContain("connect-src 'self';");
  });
});

describe("serveConfig", () => {
  it("rewrites to the app shell and caches only fingerprinted assets", () => {
    const config = serveConfig("https://c.example.com");
    expect(config.rewrites).toEqual([{ source: "**", destination: "/index.html" }]);
    const assets = config.headers.find((h) => h.source === "assets/**");
    expect(assets?.headers[0].value).toContain("immutable");
  });
});
