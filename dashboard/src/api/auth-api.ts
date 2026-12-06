import { SessionUser, sessionToken } from "./auth";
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
  /** Collectors before 0.9 have no auth endpoints: treat them as public, no login. */
  config: async (): Promise<AuthConfig> => {
    try {
      const response = await fetch(`${COLLECTOR_URL}/v1/auth/config`);
      if (!response.ok) return { public_dashboard: true, login: false };
      return response.json();
    } catch {
      return { public_dashboard: true, login: false };
    }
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

  logout: async (): Promise<void> => {
    const token = sessionToken();
    if (token) {
      try {
        await fetch(`${COLLECTOR_URL}/v1/auth/logout`, { method: "POST", headers: { Authorization: `Bearer ${token}` } });
      } catch {
        // signing out locally is what matters
      }
    }
  },
};
