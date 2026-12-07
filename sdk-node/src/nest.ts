import { ClientOrOptions, errorName, toClient } from "./framework-shared.js";
import { EXPRESS_ERROR, ExpressResponse, expressMiddleware } from "./express.js";
import { ERROR, reqlyFastify } from "./fastify.js";

/* Structural types so @nestjs/* and rxjs aren't dependencies. */
interface ObservableLike {
  constructor: new (subscribe: (subscriber: ObserverLike) => () => void) => ObservableLike;
  subscribe(observer: ObserverLike): { unsubscribe(): void };
  pipe(operator: (source: ObservableLike) => ObservableLike): ObservableLike;
}
interface ObserverLike {
  next(value: unknown): void;
  error(err: unknown): void;
  complete(): void;
}
interface NestExecutionContextLike {
  getType(): string;
  switchToHttp(): { getRequest(): unknown; getResponse(): unknown };
}
interface NestAppLike {
  getHttpAdapter(): { getType?(): string; getInstance(): unknown };
  use(...args: unknown[]): unknown;
  useGlobalInterceptors(...interceptors: unknown[]): unknown;
}

/** Nest's own 404 handler is a catch-all route ("*path", "/api*path"). */
function isNestNotFound(route: string, statusCode: number): boolean {
  return statusCode === 404 && /\*[A-Za-z_]*$/.test(route);
}

/** HttpException (and subclasses) carry their status; anything else is a 500. */
function nestErrorType(err: unknown): string | undefined {
  let status = 500;
  try {
    const e = err as { getStatus?: () => unknown } | undefined;
    if (typeof e?.getStatus === "function") status = Number(e.getStatus());
  } catch {
    status = 500; // a getStatus() that throws: still the app's error, rethrown as it is
  }
  return status >= 500 ? errorName(err) : undefined;
}

/**
 * NestJS on the Express (default) or Fastify adapter. Call it before
 * `app.listen()`:
 *
 *     const app = await NestFactory.create(AppModule);
 *     reqlyNest(app, { serviceName: "checkout-api" });
 *     await app.listen(3000);
 *
 * Routes are the full templates ("/api/users/:id", with the global prefix and
 * controller path); Nest's catch-all 404 is "__unmatched__". A global
 * interceptor records the type of exceptions that become 5xx -- HttpExceptions
 * below 500 (NotFoundException, BadRequestException, ...) are not errors.
 */
export function reqlyNest(app: NestAppLike, clientOrOptions?: ClientOrOptions) {
  const client = toClient(clientOrOptions);
  const adapter = app.getHttpAdapter();
  const fastify = adapter.getType?.() === "fastify";

  if (fastify) {
    const plugin = reqlyFastify(client);
    (adapter.getInstance() as { register(plugin: unknown): unknown }).register(plugin);
  } else {
    app.use(expressMiddleware(client, isNestNotFound));
  }

  const interceptor = {
    intercept(context: NestExecutionContextLike, next: { handle(): ObservableLike }): ObservableLike {
      const stream = next.handle();
      if (context.getType() !== "http") return stream;
      const http = context.switchToHttp();
      const mark = (err: unknown) => {
        try {
          const type = nestErrorType(err);
          if (type === undefined) return;
          if (fastify) {
            (http.getRequest() as Record<symbol, unknown>)[ERROR] = type;
          } else {
            const res = http.getResponse() as ExpressResponse;
            if (res.locals) res.locals[EXPRESS_ERROR] = type;
          }
        } catch {
          // never reaches the app
        }
      };
      // An rxjs operator built from the stream's own Observable class, so
      // rxjs doesn't have to be a dependency.
      return stream.pipe(
        (source) =>
          new source.constructor((subscriber) => {
            const subscription = source.subscribe({
              next: (value) => subscriber.next(value),
              error: (err) => {
                mark(err);
                subscriber.error(err);
              },
              complete: () => subscriber.complete(),
            });
            return () => subscription.unsubscribe();
          }),
      );
    },
  };
  app.useGlobalInterceptors(interceptor);
  return { client };
}
