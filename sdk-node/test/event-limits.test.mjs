// The collector rejects an event over one of its caps, and a whole batch
// whose service name is too long: the SDK trims instead, so an odd value
// costs a little detail, never the request.
import assert from "node:assert/strict";
import { after, before, test } from "node:test";

import { ReqlyClient } from "../dist/esm/index.js";
import { LlmUsage } from "../dist/esm/context.js";
import { reqlyFetch } from "../dist/esm/edge.js";
import { fakeCollector, options } from "./helpers.mjs";

let collector;
before(async () => {
  collector = await fakeCollector();
});
after(async () => {
  await collector.close();
});

async function shipOne(clientOptions, request) {
  collector.batches.length = 0;
  const client = new ReqlyClient(options(collector.url, clientOptions));
  client.record({ method: "GET", route: "/x", statusCode: 200, durationMs: 1, ...request });
  await client.shutdown();
  return { batch: collector.batches[0], event: collector.events()[0] };
}

test("long strings are cut to the collector's caps", async () => {
  const { batch, event } = await shipOne(
    { serviceName: "s".repeat(300), release: "r".repeat(300), environment: "e".repeat(99) },
    { method: "x".repeat(40), route: "/" + "a".repeat(2000), errorType: "E".repeat(400) },
  );
  assert.deepEqual(
    [batch.service_name.length, batch.release.length, batch.environment.length],
    [128, 128, 32],
  );
  assert.deepEqual([event.method.length, event.route.length, event.error_type.length], [16, 512, 255]);
});

test("values within the caps are untouched", async () => {
  const { event } = await shipOne({}, { method: "patch", route: "/users/:id", errorType: "TypeError", requestBytes: 0, responseBytes: 10 });
  assert.deepEqual([event.method, event.route, event.error_type], ["PATCH", "/users/:id", "TypeError"]);
  assert.deepEqual([event.request_bytes, event.response_bytes], [0, 10]);
});

test("an empty method still makes a valid event", async () => {
  const { event } = await shipOne({}, { method: "" });
  assert.equal(event.method, "UNKNOWN");
});

test("an implausible byte count is dropped, not the event", async () => {
  const { event } = await shipOne({}, { requestBytes: 1e14, responseBytes: -5 });
  assert.deepEqual([event.request_bytes, event.response_bytes], [null, null]);
});

test("durations are clamped to what the collector keeps", async () => {
  for (const [given, sent] of [[7_200_000, 3_600_000], [-3, 0], [Number.NaN, 0]]) {
    const { event } = await shipOne({}, { durationMs: given });
    assert.equal(event.duration_ms, sent, String(given));
  }
});

test("a status outside HTTP is recorded as a server error", async () => {
  for (const status of [0, 99, 600]) {
    const { event } = await shipOne({}, { statusCode: status });
    assert.deepEqual([event.status_code, event.error, event.error_type], [500, true, `InvalidStatus${status}`]);
  }
});

test("LLM usage stays within the caps; a model without a name is 'unknown'", async () => {
  const usage = new LlmUsage();
  usage.add("", 5, 5);
  usage.add("gpt", 20_000_000, 1.5); // a provider that reports fractions
  const { event } = await shipOne({}, { llm: usage.summary() });
  assert.equal(event.llm_model, "gpt");
  assert.equal(event.llm_input_tokens, 10_000_000);
  assert.deepEqual(
    Object.fromEntries(event.llm_usage.map((m) => [m.model, [m.input_tokens, m.output_tokens]])),
    { gpt: [10_000_000, 1], unknown: [0, 5] }, // the collector checks the sum: the largest model is counted first
  );
});

test("edge: a hostile Host or Content-Length, or a Response.error(), still makes a valid event", async () => {
  collector.batches.length = 0;
  const pending = [];
  const handler = reqlyFetch(async () => Response.error(), {
    serviceName: "e".repeat(300), collectorUrl: collector.url, route: "/x",
  });
  const request = new Request(`https://${"h".repeat(300)}.example/x`, {
    method: "POST", body: "x", headers: { "content-length": "99999999999999" },
  });
  await handler(request, {}, { waitUntil: (p) => pending.push(p) });
  await Promise.all(pending);
  const [batch] = collector.batches;
  const [event] = batch.events;
  assert.equal(batch.service_name.length, 128);
  assert.ok(event.host.length <= 255);
  assert.equal(event.request_bytes, null);
  assert.deepEqual([event.status_code, event.error], [500, true]);
});
