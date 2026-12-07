// Container entrypoint: copies the built dashboard to a writable directory
// (so the image itself can stay read-only), writes config.js there from the
// environment, then serves it. Lets one published image point at any
// collector:
//   docker run -e REQLY_COLLECTOR_URL=https://reqly.example.com -e REQLY_READ_KEY=... ghcr.io/tanisheesh/reqly-dashboard
import { spawn } from "node:child_process";
import { cpSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { serveConfig } from "./serve-config.mjs";

const config = {};
if (process.env.REQLY_COLLECTOR_URL) config.collectorUrl = process.env.REQLY_COLLECTOR_URL;
if (process.env.REQLY_READ_KEY) config.readKey = process.env.REQLY_READ_KEY;
// JSON.stringify escapes quotes; "<" is escaped too so a value can't close a script tag.
const json = JSON.stringify(config).replace(/</g, "\\u003c");

// A new private (0700) directory under /tmp, an emptyDir under the Helm
// chart's readOnlyRootFilesystem.
const runtimeDir = mkdtempSync(join(tmpdir(), "reqly-dashboard-"));
const site = join(runtimeDir, "site");
cpSync("/app/dist", site, { recursive: true });
writeFileSync(join(site, "config.js"), `window.__REQLY_CONFIG__ = ${json};\n`);

// Headers and rewrites; the CSP allows the collector the page will call.
const collectorUrl = process.env.REQLY_COLLECTOR_URL || process.env.REQLY_BUILD_COLLECTOR_URL;
const serveJson = join(runtimeDir, "serve.json");
writeFileSync(serveJson, JSON.stringify(serveConfig(collectorUrl), null, 2));

const port = process.env.PORT || "5173";
// No ETags: a browser's 304 for the cached shell would keep the CSP of the
// collector it was served for. Last-Modified instead changes on every start,
// as the copy above gets fresh timestamps, and so does a new collector URL.
const server = spawn("serve", ["-c", serveJson, "-l", port, "--no-etag", site], { stdio: "inherit" });
for (const signal of ["SIGINT", "SIGTERM"]) process.on(signal, () => server.kill(signal));
server.on("exit", (code) => process.exit(code ?? 0));
