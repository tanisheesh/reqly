import { ResolvedConfig } from "./config.js";
import { collectorHeaders } from "./ingest.js";

/** Uploads the app's OpenAPI spec (PUT /v1/services/{service}/openapi), for
 * drift reports. Never throws; failures are logged. */
export async function pushOpenapi(config: ResolvedConfig, source: (() => unknown) | undefined): Promise<void> {
  try {
    if (!source) {
      console.warn(
        "reqly: pushOpenapi needs a spec: pass the document or a function returning it " +
          "(Fastify with @fastify/swagger is picked up by itself)",
      );
      return;
    }
    const spec = await source();
    if (!spec || typeof spec !== "object") return;
    const url = `${config.collectorUrl}/v1/services/${encodeURIComponent(config.serviceName)}/openapi`;
    const response = await fetch(url, {
      method: "PUT",
      headers: collectorHeaders(config.apiKey),
      body: JSON.stringify(spec),
      signal: AbortSignal.timeout(10_000),
    });
    if (!response.ok) console.warn(`reqly: OpenAPI spec upload failed with ${response.status}`);
  } catch (err) {
    console.warn("reqly: OpenAPI spec upload failed:", err);
  }
}
