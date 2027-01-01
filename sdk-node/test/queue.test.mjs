import assert from "node:assert/strict";
import { test } from "node:test";

import { ReqlyClient } from "../dist/esm/index.js";
import { EventQueue } from "../dist/esm/queue.js";
import { fakeCollector, options } from "./helpers.mjs";

test("the queue keeps order through any mix of push, take, drop and clear", () => {
  const queue = new EventQueue();
  let model = [];
  let next = 0;
  let seed = 7;
  const random = (n) => (seed = (seed * 48271) % 2147483647) % n;
  for (let step = 0; step < 20_000; step++) {
    const op = random(10);
    if (op < 6) {
      queue.push(next);
      model.push(next++);
    } else if (op < 8) {
      const n = random(6);
      assert.deepEqual(queue.take(n), model.splice(0, n));
    } else if (op === 8) {
      const n = random(4);
      queue.drop(n);
      model.splice(0, n);
    } else if (random(200) === 0) {
      queue.clear();
      model = [];
    }
    assert.equal(queue.length, model.length);
  }
  assert.deepEqual(queue.take(Infinity), model);
  assert.deepEqual(queue.take(5), []);
});

test("a full queue keeps the newest events and doesn't grow", async () => {
  const collector = await fakeCollector();
  const client = new ReqlyClient(options(collector.url, { maxQueueSize: 100, maxBatchSize: 1000 }));
  for (let i = 0; i < 1000; i++) client.record({ method: "GET", route: `/r${i}`, statusCode: 200, durationMs: 1 });
  assert.equal(client.stats.dropped, 900);
  await client.shutdown();
  const routes = collector.batches.flatMap((b) => b.events.map((e) => e.route));
  assert.deepEqual(routes, Array.from({ length: 100 }, (_, i) => `/r${900 + i}`));
  await collector.close?.();
});
