import { LlmUsage, requestStorage } from "./context.js";
import { ClientOrOptions, claim, countBodyBytes, elapsedMs, errorName, finalStatus, httpStatusOf, intOrUndefined, lowerHeaders, responseSize, toClient } from "./framework-shared.js";

interface KoaContextLike {
  method: string;
  path: string;
  status: number;
  headers: Record<string, unknown>;
  req: object;
  res: object;
  response: { length?: number };
  _matchedRoute?: unknown; // set by @koa/router: the full template, prefixes included
}

/**
 * Koa middleware (2 and 3). Register it first, before your routers:
 *
 *     app.use(reqlyKoa({ serviceName: "checkout-api" }));
 *     app.use(router.routes());
 *
 * Routes are @koa/router templates ("/api/users/:id", with router prefixes);
 * requests no route matched are "__unmatched__". A thrown error is recorded
 * with its status (500 unless it carries one, like ctx.throw(404)) and, for
 * 5xx, its type -- then rethrown for Koa to handle.
 */
export function reqlyKoa(clientOrOptions?: ClientOrOptions) {
  const client = toClient(clientOrOptions);

  const middleware = async (ctx: KoaContextLike, next: () => Promise<unknown>): Promise<void> => {
    if (!claim(ctx.req)) {
      await next();
      return;
    }
    const start = process.hrtime.bigint();
    const usage = new LlmUsage();
    const bodyBytes = countBodyBytes(ctx.res);
    let statusCode: number | undefined;
    let errorType: string | undefined;
    // Koa writes the body after the middleware chain returns (a stream body
    // is piped then), so record when the response has actually finished: the
    // duration and byte count then include the body. The listeners go on
    // before next(): a client that disconnects while a handler still runs
    // closes the response before the chain returns.
    let handlerDone = false;
    let responseEnded = false;
    let recorded = false;
    const record = () => {
      if (recorded) return;
      recorded = true;
      try {
        const route = ctx._matchedRoute;
        client.record({
          method: ctx.method,
          route: typeof route === "string" ? route : undefined,
          statusCode: finalStatus(ctx.res as { writableFinished?: boolean }, statusCode ?? ctx.status),
          durationMs: elapsedMs(start),
          errorType,
          requestBytes: intOrUndefined(ctx.headers["content-length"]),
          responseBytes: responseSize(ctx.response.length, bodyBytes),
          requestInfo: () => ({ method: ctx.method, path: ctx.path, headers: lowerHeaders(ctx.headers), raw: ctx }),
          llm: usage.summary(),
        });
      } catch {
        // never reaches the app
      }
    };
    const res = ctx.res as { writableFinished?: boolean; once?: (event: string, listener: () => void) => unknown };
    const listens = typeof res.once === "function";
    if (listens) {
      // Before the chain returns, only note the end: the status and error
      // type are known once it has.
      const ended = () => {
        responseEnded = true;
        if (handlerDone) record();
      };
      try {
        res.once?.("finish", ended);
        res.once?.("close", ended); // client aborted
      } catch {
        // an odd response object: recorded when the chain returns instead
      }
    }
    try {
      await requestStorage.run(usage, () => next());
    } catch (err) {
      // Koa sets the status only after the error leaves every middleware.
      statusCode = httpStatusOf(err);
      if (statusCode >= 500) errorType = errorName(err);
      throw err;
    } finally {
      handlerDone = true;
      if (responseEnded || res.writableFinished || !listens) record();
    }
  };
  return Object.assign(middleware, { client });
}
