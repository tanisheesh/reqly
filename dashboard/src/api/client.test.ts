import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { clearSession, currentSession, saveSession, SIGNED_OUT_EVENT, sessionToken } from "./auth";
import { api, authApi, HttpError } from "./client";

type FetchCall = [string, RequestInit | undefined];

function mockFetch(status: number, body: unknown = {}) {
  const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) =>
    new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }),
  );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function headersOf(call: FetchCall): Record<string, string> {
  return (call[1]?.headers ?? {}) as Record<string, string>;
}

const future = () => new Date(Date.now() + 3_600_000).toISOString();

beforeEach(() => localStorage.clear());
afterEach(() => vi.unstubAllGlobals());

describe("api client", () => {
  it("sends the read key when nobody is signed in", async () => {
    const fetchMock = mockFetch(200, { services: ["shop"] });
    expect(await api.listServices()).toEqual({ services: ["shop"] });
    const call = fetchMock.mock.calls[0] as FetchCall;
    expect(call[0]).toMatch(/\/v1\/services$/);
    expect(headersOf(call)["X-Reqly-Key"]).toBeTruthy();
    expect(headersOf(call).Authorization).toBeUndefined();
  });

  it("sends the session token instead once signed in", async () => {
    saveSession("tok-123", future(), { id: 1, username: "ana", is_admin: false });
    const fetchMock = mockFetch(200, { services: [] });
    await api.listServices();
    const headers = headersOf(fetchMock.mock.calls[0] as FetchCall);
    expect(headers.Authorization).toBe("Bearer tok-123");
    expect(headers["X-Reqly-Key"]).toBeUndefined();
  });

  it("drops an expired session on 401 and signals sign-out", async () => {
    saveSession("tok-old", future(), { id: 1, username: "ana", is_admin: false });
    mockFetch(401, { detail: "session expired" });
    const signedOut = vi.fn();
    window.addEventListener(SIGNED_OUT_EVENT, signedOut);
    const failure = await api.listServices().catch((e: unknown) => e);
    window.removeEventListener(SIGNED_OUT_EVENT, signedOut);
    expect(failure).toBeInstanceOf(HttpError);
    expect((failure as HttpError).status).toBe(401);
    expect(sessionToken()).toBeNull();
    expect(signedOut).toHaveBeenCalledOnce();
  });

  it("puts the route and environment filters in the summary query", async () => {
    const fetchMock = mockFetch(200, {});
    await api.getMetricsSummary("shop api", "/orders/{id}", "24h", "prod");
    const url = new URL((fetchMock.mock.calls[0] as FetchCall)[0]);
    expect(url.pathname).toBe("/v1/metrics/summary");
    expect(Object.fromEntries(url.searchParams)).toEqual({
      service_name: "shop api", window: "24h", route: "/orders/{id}", environment: "prod",
    });
  });

  it("treats a collector without auth endpoints (a 404) as public", async () => {
    mockFetch(404, { detail: "Not Found" });
    expect(await authApi.config()).toEqual({ public_dashboard: true, login: false });
  });

  it("does not take a failing collector for a public one", async () => {
    mockFetch(503, { detail: "database unavailable" });
    await expect(authApi.config()).rejects.toThrow("database unavailable");
    vi.stubGlobal("fetch", vi.fn(async () => new Response("<html>proxy</html>", { status: 200 })));
    await expect(authApi.config()).rejects.toThrow();
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("network down"); }));
    await expect(authApi.config()).rejects.toThrow("network down");
  });

  it("keeps a new session when a request made with the old one gets a 401", async () => {
    saveSession("tok-old", future(), { id: 1, username: "ana", is_admin: false });
    vi.stubGlobal("fetch", vi.fn(async () => {
      saveSession("tok-new", future(), { id: 1, username: "ana", is_admin: false }); // signed in meanwhile
      return new Response("{}", { status: 401 });
    }));
    await api.listServices().catch(() => undefined);
    expect(sessionToken()).toBe("tok-new");
  });

  it("signals sign-out when the stored session expires locally", async () => {
    saveSession("tok-old", new Date(Date.now() - 1000).toISOString(), { id: 1, username: "ana", is_admin: false });
    const signedOut = vi.fn();
    window.addEventListener(SIGNED_OUT_EVENT, signedOut);
    expect(sessionToken()).toBeNull();
    await Promise.resolve(); // the event is sent after the read returns
    window.removeEventListener(SIGNED_OUT_EVENT, signedOut);
    expect(signedOut).toHaveBeenCalledOnce();
  });

  it("revokes a session with a bounded request that never throws", async () => {
    const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) => {
      throw new TypeError("collector gone");
    });
    vi.stubGlobal("fetch", fetchMock);
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    await expect(authApi.logout("tok-1")).resolves.toBeUndefined();
    const call = fetchMock.mock.calls[0] as FetchCall; // asserted here: logout swallows its own errors
    expect(call[1]?.signal).toBeInstanceOf(AbortSignal);
    expect(headersOf(call).Authorization).toBe("Bearer tok-1");
    expect(warn).toHaveBeenCalledOnce();
    warn.mockRestore();
  });

  it("keeps a session in memory when storage is unavailable, and it still has a token", () => {
    vi.stubGlobal("localStorage", {
      getItem: () => null,
      setItem: () => {
        throw new DOMException("storage is off", "SecurityError"); // private mode, storage blocked
      },
      removeItem: () => undefined,
    });
    saveSession("tok-mem", future(), { id: 1, username: "ana", is_admin: false });
    expect(currentSession()?.token).toBe("tok-mem");
    expect(sessionToken()).toBe("tok-mem");
    clearSession();
    expect(currentSession()).toBeNull();
  });
});
