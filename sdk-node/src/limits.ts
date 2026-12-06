/**
 * The collector's caps on one event (collector/app/event_limits.py).
 *
 * The collector rejects an event over any cap, and a whole batch whose
 * service name is too long. The SDK trims to the caps instead, so an odd
 * value (a long route, a client's made-up Content-Length, a model with no
 * name) costs a little detail, never the request. No `node:` modules: the
 * edge build uses it too.
 */
import type { WireEvent } from "./ingest.js";

export const MAX_SERVICE_NAME_LEN = 128;
export const MAX_ROUTE_LEN = 512;
export const MAX_METHOD_LEN = 16;
/** error_type, host, llm_model */
export const MAX_SHORT_TEXT_LEN = 255;
export const MAX_RELEASE_LEN = 128;
export const MAX_ENVIRONMENT_LEN = 32;
export const MAX_CONSUMER_ID_LEN = 128;
/** Collectors before 0.16 take up to 300 000. */
export const MAX_DURATION_MS = 3_600_000;
export const MAX_BYTES = 10 * 1024 ** 3;
export const MAX_TOKENS = 10_000_000;
/** Models listed per request. */
export const MAX_MODELS_PER_REQUEST = 16;
export const UNKNOWN_MODEL = "unknown";

export function clip(value: string | null | undefined, limit: number): string | null {
  return value === null || value === undefined ? null : value.slice(0, limit);
}

/** A model name as the collector takes it: at most 255 characters, never empty. */
export function modelName(model: unknown): string {
  return String(model).slice(0, MAX_SHORT_TEXT_LEN) || UNKNOWN_MODEL;
}

function byteCount(value: number | null): number | null {
  return value !== null && Number.isInteger(value) && value >= 0 && value <= MAX_BYTES ? value : null;
}

/** Whole, non-negative, at most MAX_TOKENS; null when not a finite number. */
function tokens(value: number | null | undefined): number | null {
  if (value === null || value === undefined || !Number.isFinite(value)) return null;
  return Math.min(Math.max(Math.floor(value), 0), MAX_TOKENS);
}

/** The event with every value inside the collector's caps (changed in place). */
export function fitEvent(event: WireEvent): WireEvent {
  if (!(event.status_code >= 100 && event.status_code <= 599)) {
    // e.g. 0 from Response.error(): not an HTTP answer
    event.error_type ??= `InvalidStatus${event.status_code}`;
    event.status_code = 500;
    event.error = true;
  }
  event.method = event.method.slice(0, MAX_METHOD_LEN) || "UNKNOWN";
  event.route = event.route.slice(0, MAX_ROUTE_LEN);
  event.duration_ms = event.duration_ms > 0 ? Math.min(event.duration_ms, MAX_DURATION_MS) : 0; // NaN too
  event.error_type = clip(event.error_type, MAX_SHORT_TEXT_LEN);
  event.host = clip(event.host, MAX_SHORT_TEXT_LEN);
  event.request_bytes = byteCount(event.request_bytes);
  event.response_bytes = byteCount(event.response_bytes);
  event.consumer_id = clip(event.consumer_id, MAX_CONSUMER_ID_LEN);
  if (event.llm_input_tokens !== undefined) event.llm_input_tokens = tokens(event.llm_input_tokens);
  if (event.llm_output_tokens !== undefined) event.llm_output_tokens = tokens(event.llm_output_tokens);
  // The collector checks the sum of all models: each (largest first) gets at most what is left.
  let leftIn = MAX_TOKENS;
  let leftOut = MAX_TOKENS;
  for (const usage of event.llm_usage ?? []) {
    usage.input_tokens = Math.min(tokens(usage.input_tokens) ?? 0, leftIn);
    usage.output_tokens = Math.min(tokens(usage.output_tokens) ?? 0, leftOut);
    leftIn -= usage.input_tokens;
    leftOut -= usage.output_tokens;
  }
  return event;
}
