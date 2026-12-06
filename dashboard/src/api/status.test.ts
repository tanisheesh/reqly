import { afterEach, describe, expect, it, vi } from "vitest";

import { fetchCollectorStatus } from "./status";

afterEach(() => vi.unstubAllGlobals());

function answer(status: number, body: unknown) {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(body), { status })));
}

describe("fetchCollectorStatus", () => {
  it("is ok only when the collector says it is ready", async () => {
    answer(200, { status: "ready", database: "ok" });
    expect(await fetchCollectorStatus()).toBe("ok");
  });

  it("is degraded on a 503, an unexpected body or a network failure", async () => {
    answer(503, { status: "unavailable" });
    expect(await fetchCollectorStatus()).toBe("degraded");
    answer(200, { status: "starting" });
    expect(await fetchCollectorStatus()).toBe("degraded");
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("offline"); }));
    expect(await fetchCollectorStatus()).toBe("degraded");
  });
});
