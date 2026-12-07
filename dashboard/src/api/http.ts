/** Requests to the collector: its address, the caller's credentials, and errors
 * that carry the collector's own `detail` message. */
import { clearSession, sessionToken } from "./auth";

// Settings written at container start (public/config.js) win over the ones
// baked in at build time, so one image works for any collector.
const runtimeConfig: { collectorUrl?: string; readKey?: string } =
  (window as unknown as { __REQLY_CONFIG__?: { collectorUrl?: string; readKey?: string } }).__REQLY_CONFIG__ ?? {};

export const COLLECTOR_URL =
  runtimeConfig.collectorUrl || import.meta.env.VITE_COLLECTOR_URL || "http://localhost:8000";
const READ_KEY = runtimeConfig.readKey || import.meta.env.VITE_READ_KEY || "demo-read-key";

if (!runtimeConfig.readKey && !import.meta.env.VITE_READ_KEY) {
  console.warn(
    "[reqly] No read key configured — using the default 'demo-read-key'. " +
    "Set REQLY_READ_KEY (Docker image) or VITE_READ_KEY (build) before deploying."
  );
}

async function request(path: string, init: RequestInit = {}): Promise<Response> {
  // A signed-in user's session wins; otherwise the read key (accepted while
  // the collector's PUBLIC_DASHBOARD is on).
  const token = sessionToken();
  const auth: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : { "X-Reqly-Key": READ_KEY };
  const response = await fetch(`${COLLECTOR_URL}${path}`, {
    ...init,
    headers: { ...auth, ...(init.headers as Record<string, string> | undefined) },
  });
  // An expired or revoked session: drop it and go back to the sign-in page --
  // unless the user has signed in again meanwhile, with another token.
  if (response.status === 401 && token !== null && sessionToken() === token) clearSession();
  return response;
}

export async function errorDetail(response: Response, fallback: string): Promise<string> {
  try {
    const detail = (await response.json()).detail;
    return typeof detail === "string" && detail ? detail : fallback;
  } catch {
    return fallback;
  }
}

export class HttpError extends Error {
  constructor(
    message: string,
    public readonly status: number
  ) {
    super(message);
  }
}

/** Any method, JSON body, the collector's `detail` as the error message. */
export async function callJSON<T>(method: string, path: string, body?: unknown): Promise<T> {
  const response = await request(path, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    throw new HttpError(await errorDetail(response, `${method} ${path} failed: ${response.status}`), response.status);
  }
  return response.json();
}
