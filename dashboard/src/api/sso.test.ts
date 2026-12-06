import { afterEach, describe, expect, it, vi } from "vitest";
import { authApi } from "./client";
import { ssoReturnAddress, takeSsoReturn } from "./sso";

afterEach(() => {
  window.history.replaceState(null, "", "/");
  vi.unstubAllGlobals();
});

describe("SSO return", () => {
  it("reads the one-time code once and takes it out of the address bar", () => {
    window.history.replaceState(null, "", "/services?x=1#reqly_sso=abc%2Fdef");
    expect(takeSsoReturn()).toEqual({ code: "abc/def" });
    expect(window.location.href).toBe(`${window.location.origin}/services?x=1`);
    expect(takeSsoReturn()).toBeNull();
  });

  it("reads the error the collector sent back", () => {
    window.history.replaceState(null, "", "/#reqly_sso_error=the%20email%20isn%27t%20verified");
    expect(takeSsoReturn()).toEqual({ error: "the email isn't verified" });
  });

  it("leaves other fragments alone", () => {
    window.history.replaceState(null, "", "/#section-2");
    expect(takeSsoReturn()).toBeNull();
    expect(window.location.hash).toBe("#section-2");
  });

  it("returns to this page without its fragment", () => {
    window.history.replaceState(null, "", "/a?b=1#c");
    expect(ssoReturnAddress()).toBe(`${window.location.origin}/a?b=1`);
    expect(authApi.ssoStartUrl("https://dash.example/a?b=1")).toMatch(
      /\/v1\/auth\/oidc\/start\?return_to=https%3A%2F%2Fdash\.example%2Fa%3Fb%3D1$/,
    );
  });

  it("trades the code for a session", async () => {
    const fetchMock = vi.fn(async () => Response.json({ token: "t", expires_at: "2027-01-01T00:00:00Z", user: { id: 1, username: "a@acme.test", is_admin: false } }));
    vi.stubGlobal("fetch", fetchMock);
    const result = await authApi.ssoExchange("abc");
    expect(result.user.username).toBe("a@acme.test");
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toMatch(/\/v1\/auth\/oidc\/exchange$/);
    expect(JSON.parse(init.body as string)).toEqual({ code: "abc" });
  });

  it("surfaces the collector's reason when the code is refused", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ detail: "this sign-in code expired" }, { status: 401 })));
    await expect(authApi.ssoExchange("old")).rejects.toThrow("this sign-in code expired");
  });
});
