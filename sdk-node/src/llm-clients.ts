import { LlmUsage, requestStorage, usageFromResponse } from "./context.js";

/**
 * Token usage from LLM clients without recordLlmUsage() calls:
 *
 *   const openai = instrumentOpenAI(new OpenAI());
 *   const anthropic = instrumentAnthropic(new Anthropic());
 *
 * Patches that one client (never the classes): its create methods -- OpenAI
 * chat completions, Responses, completions and embeddings; Anthropic messages
 * -- add each call's tokens to the request that made it. Streams count when
 * they finish; OpenAI chat streams only report usage with
 * `stream_options: { include_usage: true }`. Works with OpenAI-compatible
 * clients shaped the same way. Never throws into the app, and returns the
 * provider's own promise, so `.withResponse()` and friends keep working.
 */

const OPENAI_METHODS = [["chat", "completions"], ["responses"], ["completions"], ["embeddings"]];
const ANTHROPIC_METHODS = [["messages"]];
const PATCHED = Symbol.for("reqly.instrumented");

/** The value at `path` inside nested objects, or undefined. */
function field(value: unknown, ...path: string[]): unknown {
  let current = value;
  for (const name of path) current = isObject(current) ? current[name] : undefined;
  return current;
}

function add(usage: LlmUsage | undefined, found: [string, number, number] | undefined): void {
  if (usage && found) usage.add(found[0].slice(0, 255), found[1], found[2]);
}

/** Usage seen in a stream's chunks (OpenAI chat, Responses, Anthropic events). */
class StreamTally {
  model: string | undefined;
  input = 0;
  output = 0;
  seen = false;

  observe(chunk: unknown): void {
    if (!isObject(chunk)) return;
    if (chunk.type === "message_start") {
      const model = field(chunk, "message", "model");
      if (typeof model === "string") this.model = model;
      this.input = Number(field(chunk, "message", "usage", "input_tokens") ?? 0);
      this.output = Number(field(chunk, "message", "usage", "output_tokens") ?? 0);
      this.seen = true;
    } else if (chunk.type === "message_delta") {
      const output = field(chunk, "usage", "output_tokens");
      if (output !== undefined) {
        this.output = Number(output);
        this.seen = true;
      }
    } else if (chunk.type === "response.completed") {
      this.take(usageFromResponse(chunk.response));
    } else if (chunk.usage) {
      this.take(usageFromResponse(chunk));
    }
    if (this.model === undefined && typeof chunk.model === "string") this.model = chunk.model;
  }

  private take(found: [string, number, number] | undefined): void {
    if (!found) return;
    [this.model, this.input, this.output] = found;
    this.seen = true;
  }

  result(): [string, number, number] | undefined {
    return this.seen ? [this.model ?? "unknown", this.input, this.output] : undefined;
  }
}

type AnyFunction = (...args: unknown[]) => unknown;
type Bag = Record<PropertyKey, unknown>;
type Thenable = Bag & { then(onFulfilled: (value: unknown) => void, onRejected: (reason: unknown) => void): unknown };

function isObject(value: unknown): value is Bag {
  return (typeof value === "object" && value !== null) || typeof value === "function";
}

function isThenable(value: unknown): value is Thenable {
  return isObject(value) && typeof value.then === "function";
}

function watchStream(stream: unknown, usage: LlmUsage | undefined): void {
  if (!isObject(stream)) return;
  const own = stream[Symbol.asyncIterator];
  if (typeof own !== "function") return;
  const iterate = own.bind(stream) as () => AsyncIterator<unknown>;
  stream[Symbol.asyncIterator] = async function* () {
    const tally = new StreamTally();
    try {
      for await (const chunk of { [Symbol.asyncIterator]: iterate }) {
        try {
          tally.observe(chunk);
        } catch {
          // an unreadable chunk costs its usage, not the stream
        }
        yield chunk;
      }
    } finally {
      add(usage, tally.result());
    }
  };
}

/**
 * The clients' stream helpers (openai 7.6x `responses.stream()`, for one)
 * take create()'s promise and call `_thenUnwrap()` on it, which parses the
 * response again into a new stream object: the one they iterate. Watch that
 * one too. Only a stream that is iterated counts, so this never counts twice.
 */
function watchUnwrapped(promise: Bag, usage: LlmUsage): void {
  const unwrap = promise._thenUnwrap;
  if (typeof unwrap !== "function") return;
  promise._thenUnwrap = function (this: unknown, transform: (value: unknown, props: unknown) => unknown) {
    return (unwrap as AnyFunction).call(this, (value: unknown, props: unknown) => {
      try {
        watchStream(value, usage);
      } catch {
        // never into the app
      }
      return transform(value, props);
    });
  };
}

function wrap(create: AnyFunction): AnyFunction {
  return function (this: unknown, ...args: unknown[]) {
    const usage = requestStorage.getStore(); // the request that made the call
    const result = create.apply(this, args);
    if (usage && isThenable(result)) {
      const params = args[0];
      const streaming = isObject(params) && Boolean(params.stream);
      if (streaming && typeof result._thenUnwrap === "function") watchUnwrapped(result, usage);
      // Not awaited: the caller gets create()'s own promise back, unchanged.
      result.then(
        (value: unknown) => {
          try {
            if (streaming) watchStream(value, usage);
            else add(usage, usageFromResponse(value));
          } catch {
            // never into the app
          }
        },
        () => {}, // the caller sees the rejection on its own promise
      );
    }
    return result;
  };
}

function instrument<T>(client: T, paths: string[][]): T {
  if (!isObject(client) || client[PATCHED]) return client;
  let patched = 0;
  for (const path of paths) {
    let resource: unknown = client;
    for (const name of path) resource = isObject(resource) ? resource[name] : undefined;
    if (!isObject(resource) || typeof resource.create !== "function") continue;
    resource.create = wrap((resource.create as AnyFunction).bind(resource));
    patched += 1;
  }
  if (patched === 0) console.warn("reqly: this client has none of the create methods to instrument");
  else (client as Bag)[PATCHED] = true;
  return client;
}

/** Count the tokens of every call made with this OpenAI (or OpenAI-compatible) client. */
export function instrumentOpenAI<T>(client: T): T {
  return instrument(client, OPENAI_METHODS);
}

/** Count the tokens of every call made with this Anthropic client. */
export function instrumentAnthropic<T>(client: T): T {
  return instrument(client, ANTHROPIC_METHODS);
}
