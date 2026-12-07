import { LlmUsage, requestStorage } from "./context.js";
import { ClientOrOptions, claim, countBodyBytes, elapsedMs, errorName, intOrUndefined, lowerHeaders, responseSize, toClient } from "./framework-shared.js";

interface FastifyRequestLike {
  method: string;
  url: string;
  headers: Record<string, unknown>;
  routeOptions?: { url?: string };
  routerPath?: string; // Fastify < 4.10
  [key: symbol]: unknown;
}
interface FastifyReplyLike {
  statusCode: number;
  getHeader(name: string): unknown;
  raw?: unknown; // the node:http response
}
type Done = (err?: Error) => void;
interface FastifyLike {
  addHook(name: "onRequest", hook: (req: FastifyRequestLike, reply: FastifyReplyLike, done: Done) => void): unknown;
  addHook(name: "onError", hook: (req: FastifyRequestLike, reply: FastifyReplyLike, err: Error, done: Done) => void): unknown;
  addHook(name: "onResponse", hook: (req: FastifyRequestLike, reply: FastifyReplyLike, done: Done) => void): unknown;
}

const START = Symbol("reqly.start");
const USAGE = Symbol("reqly.usage");
export const ERROR = Symbol("reqly.error");
const OWNER = Symbol("reqly.owner");
const BYTES = Symbol("reqly.bytes");

/**
 * Fastify plugin (4 and 5):
 *
 *     await app.register(reqlyFastify({ serviceName: "checkout-api" }));
 *
 * Hooks are added to the root instance, so every route is covered.
 */
export function reqlyFastify(clientOrOptions?: ClientOrOptions) {
  const client = toClient(clientOrOptions);

  const plugin = (fastify: FastifyLike, _opts: unknown, done: Done) => {
    // pushOpenapi: true -> the spec from @fastify/swagger, read on the first request
    client.useOpenapiSource(() => {
      const swagger = (fastify as unknown as { swagger?: () => unknown }).swagger;
      if (typeof swagger !== "function") throw new Error("@fastify/swagger is not registered");
      return swagger.call(fastify);
    });
    fastify.addHook("onRequest", (req, reply, next) => {
      if (!claim(req)) return next();
      req[OWNER] = plugin;
      req[START] = process.hrtime.bigint();
      req[BYTES] = countBodyBytes(reply.raw);
      const usage = new LlmUsage();
      req[USAGE] = usage;
      requestStorage.run(usage, () => next());
    });
    fastify.addHook("onError", (req, _reply, err, next) => {
      req[ERROR] = errorName(err);
      next();
    });
    fastify.addHook("onResponse", (req, reply, next) => {
      if (req[OWNER] !== plugin) return next(); // another Reqly plugin records it
      try {
        const start = req[START] as bigint | undefined;
        if (start !== undefined) {
          client.record({
            method: req.method,
            route: req.routeOptions?.url ?? req.routerPath,
            statusCode: reply.statusCode,
            durationMs: elapsedMs(start),
            // like the other integrations, only errors that end in a 5xx
            // (a 400 validation error is the app answering)
            errorType: reply.statusCode >= 500 ? (req[ERROR] as string | undefined) : undefined,
            requestBytes: intOrUndefined(req.headers["content-length"]),
            responseBytes: responseSize(
              reply.getHeader("content-length"),
              (req[BYTES] as (() => number | undefined) | undefined) ?? (() => undefined),
            ),
            requestInfo: () => ({
              method: req.method,
              path: req.url.split("?")[0],
              headers: lowerHeaders(req.headers),
              raw: req,
            }),
            llm: (req[USAGE] as LlmUsage | undefined)?.summary(),
          });
        }
      } catch {
        // never reaches the app
      }
      next();
    });
    done();
  };
  // Same as fastify-plugin: don't encapsulate, so the hooks apply app-wide.
  (plugin as unknown as Record<symbol, unknown>)[Symbol.for("skip-override")] = true;
  (plugin as unknown as Record<symbol, unknown>)[Symbol.for("fastify.display-name")] = "reqly";
  return Object.assign(plugin, { client });
}
