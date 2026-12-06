import { HttpError } from "./api/client";

/** A short message for a failed request: a per-feature hint for its status
 * when there is one, the collector's own `detail` otherwise. Never a stack. */
export function describeError(error: unknown, hints: Partial<Record<number, string>> = {}): string {
  if (error instanceof HttpError) {
    const hint = hints[error.status];
    if (hint) return hint;
    if (error.status === 401) {
      return "The collector rejected the dashboard's credentials (401). Sign in again, or check the read key.";
    }
    return error.message;
  }
  return error instanceof Error && error.message ? error.message : "Something went wrong.";
}

/** A 404: the feature isn't set up (no spec uploaded) or the collector is too old for it. */
export function isNotFound(error: unknown): boolean {
  return error instanceof HttpError && error.status === 404;
}
