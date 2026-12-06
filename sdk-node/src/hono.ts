import { LlmUsage, requestStorage } from "./context.js";
import { ClientOrOptions, claim, elapsedMs, intOrUndefined, toClient } from "./framework-shared.js";

interface HonoRoute {
  path: string;
  method: string;
}
interface HonoContextLike {
  req: {
    method: string;
    path: string;
    raw: { headers: { forEach(cb: (value: string, key: string) => void): void } };
    header(name: string): string | undefined;
    matchedRoutes?: HonoRoute[];
    routeIndex?: number;
    routePath?: string;
  };
  res: { status: number; headers: { get(name: string): string | null } };
  error?: Error;
}

/**
 * The route of the handler that ran. After `next()` returns, routeIndex
 * points at the last handler Hono executed: the route handler, or -- when
 * nothing matched -- the last middleware, recognizable as an "ALL" route
 * with a wildcard path ("/*", "/api/*"), which means no route (404).
 */
function honoRoute(c: HonoContextLike): string | undefined {
  const routes = c.req.matchedRoutes ?? [];
  const index = typeof c.req.routeIndex === "number" ? c.req.routeIndex : routes.length - 1;
  const route = routes[index];
  if (!route) return undefined;
  if (route.method === "ALL" && route.path.includes("*")) return undefined;
  return route.path;
}

/**
 * Hono middleware (Node.js runtime):
 *
 *     app.use(reqlyHono({ serviceName: "checkout-api" }));
 *
 * The route is the matched handler's path ("/users/:id").
 */
export function reqlyHono(clientOrOptions?: ClientOrOptions) {
  const client = toClient(clientOrOptions);

  const middleware = async (c: HonoContextLike, next: () => Promise<void>): Promise<void> => {
    if (!claim(c.req.raw)) return next();
    const start = process.hrtime.bigint();
    const usage = new LlmUsage();
    try {
      await requestStorage.run(usage, () => next());
    } finally {
      try {
        const route = honoRoute(c);
        client.record({
          method: c.req.method,
          route,
          statusCode: c.res.status,
          durationMs: elapsedMs(start),
          errorType: c.error?.name,
          requestBytes: intOrUndefined(c.req.header("content-length")),
          responseBytes: intOrUndefined(c.res.headers.get("content-length")),
          requestInfo: () => {
            const headers: Record<string, string> = {};
            c.req.raw.headers.forEach((value, key) => {
              headers[key.toLowerCase()] = value;
            });
            return { method: c.req.method, path: c.req.path, headers, raw: c };
          },
          llm: usage.summary(),
        });
      } catch {
        // never reaches the app
      }
    }
  };
  return Object.assign(middleware, { client });
}
