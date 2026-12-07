import { SessionUser } from "./auth";
import { COLLECTOR_URL, errorDetail, HttpError } from "./http";

export interface AuthConfig {
  public_dashboard: boolean;
  login: boolean;
  /** Single sign-on through the collector's OIDC provider (collector 0.16+). */
  sso?: { name: string } | null;
}

export interface LoginResult {
  token: string;
  expires_at: string;
  user: SessionUser;
}

export const authApi = {
  /** Collectors before 0.9 have no auth endpoints (a 404): public, no login.
   * Any other failure throws, so it is retried rather than cached as public. */
  config: async (): Promise<AuthConfig> => {
    const response = await fetch(`${COLLECTOR_URL}/v1/auth/config`);
    if (response.status === 404) return { public_dashboard: true, login: false };
    if (!response.ok) {
      throw new HttpError(await errorDetail(response, `The collector answered ${response.status}.`), response.status);
    }
    const config: unknown = await response.json();
    if (typeof config !== "object" || config === null || !("public_dashboard" in config)) {
      throw new Error("The collector's auth settings are unreadable (is COLLECTOR_URL right?).");
    }
    return config as AuthConfig;
  },

  login: async (username: string, password: string): Promise<LoginResult> => {
    const response = await fetch(`${COLLECTOR_URL}/v1/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }),
    });
    if (!response.ok) {
      const fallback = response.status === 429 ? "Too many attempts; wait a minute." : "Sign-in failed.";
      throw new HttpError(await errorDetail(response, fallback), response.status);
    }
    return response.json();
  },

  /** Where the browser goes to sign in with SSO; it comes back to `returnTo`. */
  ssoStartUrl: (returnTo: string): string =>
    `${COLLECTOR_URL}/v1/auth/oidc/start?return_to=${encodeURIComponent(returnTo)}`,

  /** Trades the one-time code from the SSO callback for a session. */
  ssoExchange: async (code: string): Promise<LoginResult> => {
    const response = await fetch(`${COLLECTOR_URL}/v1/auth/oidc/exchange`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code }),
    });
    if (!response.ok) throw new HttpError(await errorDetail(response, "Sign-in failed."), response.status);
    return response.json();
  },

  /** Revokes `token` on the collector, best effort and bounded: the caller
   * has already signed out locally and doesn't wait on this. */
  logout: async (token: string): Promise<void> => {
    try {
      await fetch(`${COLLECTOR_URL}/v1/auth/logout`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
        signal: AbortSignal.timeout(5000),
      });
    } catch (err: unknown) {
      // The session is gone locally either way; it also expires on the collector.
      console.warn("[reqly] could not revoke the session on the collector", err);
    }
  },
};
