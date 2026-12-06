import { ReqlyClient } from "./client.js";
import { LlmUsage, RequestInfo, requestStorage } from "./context.js";
import { ClientOrOptions, claim, countBodyBytes, elapsedMs, finalStatus, httpStatusOf, intOrUndefined, lowerHeaders, responseSize, toClient } from "./framework-shared.js";

/* Minimal structural types so Express isn't a dependency. */
interface ExpressRequest {
  method: string;
  path?: string;
  originalUrl?: string;
  baseUrl?: string;
  route?: { path?: unknown };
  headers: Record<string, unknown>;
}
export interface ExpressResponse {
  statusCode: number;
  writableFinished?: boolean;
  locals: Record<string, unknown>;
  getHeader(name: string): unknown;
  once(event: "finish" | "close", listener: () => void): unknown;
}
type Next = (err?: unknown) => void;

export const EXPRESS_ERROR = "__reqlyErrorType";

/**
 * Express middleware (4 and 5). Register it before your routes:
 *
 *     const reqly = reqlyExpress({ serviceName: "checkout-api" });
 *     app.use(reqly);
 *     // ...routes...
 *     app.use(reqly.errorHandler); // optional: records the thrown error's type
 *
 * Routes are recorded as Express templates ("/users/:id", with the router's
 * mount path), requests no route matched as "__unmatched__".
 */
export function reqlyExpress(clientOrOptions?: ClientOrOptions) {
  return expressMiddleware(toClient(clientOrOptions));
}

export function expressMiddleware(client: ReqlyClient, isUnmatched?: (route: string, statusCode: number) => boolean) {
  const middleware = (req: ExpressRequest, res: ExpressResponse, next: Next): void => {
    if (!claim(req)) return next();
    const start = process.hrtime.bigint();
    const usage = new LlmUsage();
    const bodyBytes = countBodyBytes(res);
    // The template is captured when Express assigns req.route: at that
    // moment req.baseUrl is the router's mount path. By the time the
    // response finishes, an error leaving a sub-router has already reset it.
    let matched: string | undefined;
    let routeValue: unknown;
    try {
      Object.defineProperty(req, "route", {
        configurable: true,
        enumerable: true,
        get: () => routeValue,
        set: (value: { path?: unknown } | undefined) => {
          routeValue = value;
          if (value && typeof value.path === "string") matched = (req.baseUrl ?? "") + value.path;
        },
      });
    } catch {
      // a frozen request object: fall back to reading req.route at the end
    }
    let done = false;
    const finish = () => {
      if (done) return;
      done = true;
      try {
        const routePath = req.route?.path;
        let route = matched ?? (typeof routePath === "string" ? (req.baseUrl ?? "") + routePath : undefined);
        if (route !== undefined && isUnmatched?.(route, res.statusCode)) route = undefined;
        client.record({
          method: req.method,
          route: route === "" ? "/" : route,
          statusCode: finalStatus(res, res.statusCode),
          durationMs: elapsedMs(start),
          errorType: res.locals?.[EXPRESS_ERROR] as string | undefined,
          requestBytes: intOrUndefined(req.headers["content-length"]),
          responseBytes: responseSize(res.getHeader("content-length"), bodyBytes),
          requestInfo: (): RequestInfo => ({
            method: req.method,
            path: req.path ?? req.originalUrl ?? "/",
            headers: lowerHeaders(req.headers),
            raw: req,
          }),
          llm: usage.summary(),
        });
      } catch {
        // never reaches the app
      }
    };
    res.once("finish", finish);
    res.once("close", finish); // client aborted
    requestStorage.run(usage, () => next());
  };

  // Like the other integrations, only an error that becomes a 5xx is an
  // error: next(createError(404)) or a thrown 400 is the app answering.
  const errorHandler = (err: unknown, _req: ExpressRequest, res: ExpressResponse, next: Next): void => {
    if (res.locals && httpStatusOf(err) >= 500) res.locals[EXPRESS_ERROR] = (err as Error | undefined)?.name ?? "Error";
    next(err);
  };

  return Object.assign(middleware, { client, errorHandler });
}
