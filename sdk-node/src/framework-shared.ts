/** Helpers every framework adapter shares: the client, timing, sizes and status. */
import { ReqlyClient } from "./client.js";
import { ReqlyOptions } from "./config.js";

export type ClientOrOptions = ReqlyClient | ReqlyOptions | undefined;

export function toClient(clientOrOptions: ClientOrOptions): ReqlyClient {
  return clientOrOptions instanceof ReqlyClient ? clientOrOptions : new ReqlyClient(clientOrOptions);
}

// Set on a request by the first Reqly middleware that sees it. A second
// one (registered twice, or two clients) leaves the request alone instead
// of recording it again.
const CLAIMED = Symbol.for("reqly.claimed");

export function claim(target: object): boolean {
  const t = target as Record<symbol, unknown>;
  if (t[CLAIMED]) return false;
  t[CLAIMED] = true;
  return true;
}

export function elapsedMs(start: bigint): number {
  return Number(process.hrtime.bigint() - start) / 1e6;
}

export function lowerHeaders(headers: Record<string, unknown>): Record<string, string | undefined> {
  const out: Record<string, string | undefined> = {};
  for (const [key, value] of Object.entries(headers)) {
    out[key.toLowerCase()] = Array.isArray(value) ? value.join(", ") : value === undefined ? undefined : String(value);
  }
  return out;
}

export function intOrUndefined(value: unknown): number | undefined {
  const n = Number(value);
  return value !== undefined && value !== null && value !== "" && Number.isInteger(n) && n >= 0 ? n : undefined;
}

// Response bodies without a Content-Length (streams, chunked, server-sent
// events, LLM token streams) are measured by counting what is written.
const BODY_BYTES = Symbol.for("reqly.bodyBytes");

export function chunkBytes(chunk: unknown, encoding: unknown): number {
  if (chunk === undefined || chunk === null || typeof chunk === "function") return 0;
  if (typeof chunk === "string") {
    return Buffer.byteLength(chunk, typeof encoding === "string" ? (encoding as BufferEncoding) : "utf8");
  }
  return chunk instanceof Uint8Array ? chunk.byteLength : 0;
}

/** Counts the body bytes written to a node:http response; returns a getter. */
export function countBodyBytes(res: unknown): () => number | undefined {
  const r = res as Record<string | symbol, unknown> | null;
  if (!r) return () => undefined;
  const existing = r[BODY_BYTES];
  if (typeof existing === "function") return existing as () => number;
  const write = r.write;
  const end = r.end;
  if (typeof write !== "function" || typeof end !== "function") return () => undefined;
  let bytes = 0;
  const patched = {
    write(this: unknown, chunk: unknown, encoding: unknown, ...rest: unknown[]) {
    try {
      bytes += chunkBytes(chunk, encoding);
    } catch {
      // never reaches the app
    }
    return (write as (...a: unknown[]) => unknown).call(this, chunk, encoding, ...rest);
    },
    end(this: unknown, chunk: unknown, encoding: unknown, ...rest: unknown[]) {
    try {
      bytes += chunkBytes(chunk, encoding);
    } catch {
      // never reaches the app
    }
    return (end as (...a: unknown[]) => unknown).call(this, chunk, encoding, ...rest);
    },
  };
  const get = () => bytes;
  try {
    r.write = patched.write;
    r.end = patched.end;
    r[BODY_BYTES] = get;
  } catch {
    // A frozen or sealed response: put back whatever was replaced, count nothing.
    try {
      r.write = write;
      r.end = end;
    } catch {
      return () => undefined; // nothing was replaced
    }
    return () => undefined;
  }
  return get;
}

/** Content-Length when the response has one, else the bytes counted. */
export function responseSize(contentLength: unknown, counted: () => number | undefined): number | undefined {
  return intOrUndefined(contentLength) ?? counted();
}

/** nginx's "client closed request": the client went away before the response
 * was finished. Recorded as is (not an error), instead of the status the
 * handler had set so far. */
export const CLIENT_CLOSED_REQUEST = 499;

export function finalStatus(res: { writableFinished?: boolean }, status: number): number {
  return res.writableFinished === false ? CLIENT_CLOSED_REQUEST : status;
}

export function httpStatusOf(err: unknown): number {
  try {
    const e = err as { status?: unknown; statusCode?: unknown } | undefined;
    const status = Number(e?.status ?? e?.statusCode);
    return Number.isInteger(status) && status >= 400 && status <= 599 ? status : 500;
  } catch {
    return 500; // a throwing getter, or a status that isn't a number (a Symbol)
  }
}

/** The thrown value's name ("TypeError"), "Error" when it has none. Reading
 * it never throws, so the app's own error is the one that propagates. */
export function errorName(err: unknown): string {
  try {
    const name = (err as { name?: unknown } | null | undefined)?.name;
    return typeof name === "string" && name ? name : "Error";
  } catch {
    return "Error"; // a getter that throws
  }
}
