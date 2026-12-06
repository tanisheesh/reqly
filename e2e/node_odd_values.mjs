// Records requests with values over the collector's caps through the built
// Node SDK, both the Node and the edge client. Used by e2e/test_e2e.py.
//   node e2e/node_odd_values.mjs <collector url> <ingest key> <service>
import { ReqlyClient } from "../sdk-node/dist/esm/index.js";
import { LlmUsage } from "../sdk-node/dist/esm/context.js";
import { reqlyFetch } from "../sdk-node/dist/esm/edge.js";

const [collectorUrl, apiKey, serviceName] = process.argv.slice(2);
const usage = new LlmUsage();
usage.add("", 5, 5);
usage.add("gpt-4o", 30_000_000, 2.5);
const client = new ReqlyClient({
  collectorUrl, apiKey, serviceName, release: "r".repeat(300), environment: "e".repeat(99), flushIntervalMs: 60_000,
});
client.record({ method: "M".repeat(40), route: "/" + "a".repeat(2000), statusCode: 200, durationMs: 7_200_000, requestBytes: 1e14, responseBytes: 1.5 });
client.record({ method: "", route: "", statusCode: 0, durationMs: Number.NaN, errorType: "E".repeat(400) });
client.record({ method: "POST", route: "/chat", statusCode: 200, durationMs: 1, llm: usage.summary() });
await client.shutdown();

const pending = [];
const edge = reqlyFetch(async () => Response.error(), { serviceName, collectorUrl, apiKey, route: "/" + "r".repeat(2000) });
await edge(
  new Request(`https://${"h".repeat(300)}.example/x`, { method: "PROPFIND", headers: { "content-length": "99999999999999" } }),
  {},
  { waitUntil: (p) => pending.push(p) },
);
await Promise.all(pending);

if (client.stats.shipped !== 3) {
  console.error("node odd values: shipped", client.stats);
  process.exit(1);
}
