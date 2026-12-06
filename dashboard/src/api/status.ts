import { COLLECTOR_URL } from "./http";

/** Readiness: the collector and its database answer. Unauthenticated. */
export const STATUS_URL = `${COLLECTOR_URL}/v1/ready`;

const TIMEOUT_MS = 5000;

/** "ok" only on a 200 whose status is ready (or ok/healthy) within 5 s; anything
 * else, a timeout included, is "degraded". Never throws. */
export async function fetchCollectorStatus(signal?: AbortSignal): Promise<"ok" | "degraded"> {
  const timeout = AbortSignal.timeout(TIMEOUT_MS);
  try {
    const response = await fetch(STATUS_URL, {
      cache: "no-store",
      signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
    });
    if (!response.ok) return "degraded";
    const body: unknown = await response.json();
    const status = typeof body === "object" && body !== null && "status" in body ? body.status : undefined;
    return status === "ready" || status === "ok" || status === "healthy" ? "ok" : "degraded";
  } catch {
    return "degraded";
  }
}
