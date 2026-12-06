/**
 * The /v1/ingest wire format and its POST, shared by the Node client and the
 * edge client. Web APIs only (fetch, CompressionStream): no `node:` modules,
 * so the edge build can use it.
 */

export const GZIP_MIN_BYTES = 1024;
/** Answers from a collector that can't read a gzipped body. */
const GZIP_REJECTED = new Set([400, 415, 422]);

/** One event as /v1/ingest takes it. The edge client sends no LLM fields. */
export interface WireEvent {
  event_id: string;
  timestamp: string;
  method: string;
  route: string;
  status_code: number;
  duration_ms: number;
  error: boolean;
  error_type: string | null;
  host: string | null;
  request_bytes: number | null;
  response_bytes: number | null;
  consumer_id: string | null;
  llm_model?: string | null;
  llm_input_tokens?: number | null;
  llm_output_tokens?: number | null;
  /** Several models in one request; omitted otherwise (ignored by collectors before 0.13). */
  llm_usage?: { model: string; input_tokens: number; output_tokens: number }[];
  /** Failed or slow requests only; omitted otherwise (ignored by collectors before 0.14). */
  trace_id?: string;
}

export interface BatchMeta {
  serviceName: string;
  sdkVersion: string;
  release?: string;
  environment?: string;
}

export function batchBody(meta: BatchMeta, events: WireEvent[]): string {
  return JSON.stringify({
    service_name: meta.serviceName,
    sdk_version: meta.sdkVersion,
    ...(meta.release ? { release: meta.release } : {}),
    ...(meta.environment ? { environment: meta.environment } : {}),
    events,
  });
}

export function collectorHeaders(apiKey: string | undefined): Record<string, string> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (apiKey) headers["X-Reqly-Key"] = apiKey;
  return headers;
}

/** The body gzipped, or undefined when the runtime can't (or it fails). */
export async function gzip(body: string): Promise<Uint8Array | undefined> {
  if (typeof CompressionStream === "undefined") return undefined;
  try {
    const stream = new Blob([body]).stream().pipeThrough(new CompressionStream("gzip"));
    return new Uint8Array(await new Response(stream).arrayBuffer());
  } catch {
    return undefined; // send it plain
  }
}

export interface Posted {
  response: Response;
  /** The collector refused gzip and took the batch plain: stop compressing. */
  gzipRefused: boolean;
}

/** POSTs one batch to /v1/ingest, gzipped when `gzipped` is given. A collector
 * that can't read gzip gets the same batch again, plain. Throws on network
 * errors and timeouts, like fetch. */
export async function postBatch(
  collectorUrl: string,
  apiKey: string | undefined,
  body: string,
  gzipped: Uint8Array | undefined,
  timeoutMs: number,
): Promise<Posted> {
  const url = `${collectorUrl}/v1/ingest`;
  const headers = collectorHeaders(apiKey);
  const plain = () => fetch(url, { method: "POST", headers, body, signal: AbortSignal.timeout(timeoutMs) });
  if (!gzipped) return { response: await plain(), gzipRefused: false };
  const response = await fetch(url, {
    method: "POST",
    headers: { ...headers, "Content-Encoding": "gzip" },
    body: gzipped,
    signal: AbortSignal.timeout(timeoutMs),
  });
  if (!GZIP_REJECTED.has(response.status)) return { response, gzipRefused: false };
  const retried = await plain();
  return { response: retried, gzipRefused: retried.ok };
}
