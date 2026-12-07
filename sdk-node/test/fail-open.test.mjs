// The integrations never put their own error in place of the app's, and an
// odd response object or a client that leaves early doesn't break recording.
import assert from "node:assert/strict";
import { request } from "node:http";
import { after, before, test } from "node:test";

import Router from "@koa/router";
import Koa from "koa";

import { reqlyHttp, reqlyKoa } from "../dist/esm/index.js";
import { fakeCollector, listen, options } from "./helpers.mjs";

let collector;
before(async () => {
  collector = await fakeCollector();
});
after(async () => {
  await collector.close();
});

test("http: an error whose name getter throws is rethrown as it is", async () => {
  collector.batches.length = 0;
  const thrown = {
    get name() {
      throw new Error("getter bug");
    },
  };
  const wrapped = reqlyHttp(() => {
    throw thrown;
  }, options(collector.url));
  let caught;
  const server = await listen((req, res) => {
    try {
      wrapped(req, res);
    } catch (err) {
      caught = err;
      res.statusCode = 500;
      res.end();
    }
  });
  await fetch(`${server.base}/x`);
  await server.close();
  await wrapped.client.flush();
  assert.equal(caught, thrown);
  assert.deepEqual(collector.events().map((e) => [e.status_code, e.error_type]), [[500, "Error"]]);
  await wrapped.client.shutdown();
});

test("http: a frozen response object is served, just not counted", () => {
  const res = Object.freeze({
    statusCode: 200,
    write: () => true,
    end: () => undefined,
    once: () => undefined,
    getHeader: () => undefined,
  });
  let served = false;
  const wrapped = reqlyHttp(() => {
    served = true;
  }, options(collector.url));
  assert.doesNotThrow(() => wrapped({ method: "GET", url: "/", headers: {} }, res));
  assert.equal(served, true);
  return wrapped.client.shutdown();
});

test("koa: a client that leaves while the handler still runs is recorded", async () => {
  collector.batches.length = 0;
  const reqly = reqlyKoa(options(collector.url));
  const app = new Koa();
  app.use(reqly);
  const router = new Router();
  router.get("/slow", async (ctx) => {
    await new Promise((resolve) => ctx.res.once("close", resolve)); // the client is gone
    ctx.body = "too late";
  });
  app.use(router.routes());
  const server = await listen(app.callback());
  await new Promise((resolve) => {
    const req = request(`${server.base}/slow`);
    req.on("error", resolve);
    req.end();
    setTimeout(() => req.destroy(), 100);
  });
  await new Promise((r) => setTimeout(r, 100));
  await server.close();
  await reqly.client.flush();
  assert.deepEqual(collector.events().map((e) => [e.method, e.route]), [["GET", "/slow"]]);
  await reqly.client.shutdown();
});
