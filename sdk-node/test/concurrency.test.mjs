// Overlapping requests each keep their own LLM usage and consumer: the
// per-request state lives in AsyncLocalStorage, so awaits in one handler
// can't leak tokens into another.
import assert from "node:assert/strict";
import { test } from "node:test";

import express from "express";
import { Hono } from "hono";

import { recordLlmUsage, ReqlyClient, reqlyExpress, reqlyHono } from "../dist/esm/index.js";
import { listen } from "./helpers.mjs";

async function work(n) {
  for (let i = 0; i < 3; i++) {
    await new Promise((resolve) => setTimeout(resolve, Math.random() * 5));
    recordLlmUsage(`m${n % 7}`, n, 1);
  }
}

function recordingClient() {
  const client = new ReqlyClient({
    collectorUrl: "http://127.0.0.1:1", serviceName: "concurrency", flushIntervalMs: 3_600_000,
    maxQueueSize: 10_000, consumer: (info) => info.path, hashConsumer: false,
  });
  const events = [];
  const push = client.queue.push.bind(client.queue);
  client.queue.push = (event) => events.push(event) && push(event);
  return { client, events };
}

function assertOwnUsage(events) {
  assert.equal(events.length, 100);
  for (const event of events) {
    const n = Number(event.consumer_id.split("/").pop());
    assert.deepEqual([event.llm_model, event.llm_input_tokens], [`m${n % 7}`, 3 * n], event.consumer_id);
  }
}

test("express: 100 overlapping requests keep their own usage", async () => {
  const { client, events } = recordingClient();
  const app = express();
  app.use(reqlyExpress(client));
  app.get("/w/:n", async (req, res) => {
    await work(Number(req.params.n));
    res.json({});
  });
  const server = await listen(app);
  await Promise.all(Array.from({ length: 100 }, async (_, i) => (await fetch(`${server.base}/w/${i + 1}`)).text()));
  await server.close();
  await client.shutdown();
  assertOwnUsage(events);
});

test("hono: 100 overlapping requests keep their own usage", async () => {
  const { client, events } = recordingClient();
  const app = new Hono();
  app.use("*", reqlyHono(client));
  app.get("/w/:n", async (c) => {
    await work(Number(c.req.param("n")));
    return c.json({});
  });
  await Promise.all(Array.from({ length: 100 }, (_, i) => app.fetch(new Request(`http://test/w/${i + 1}`))));
  await client.shutdown();
  assertOwnUsage(events);
});
