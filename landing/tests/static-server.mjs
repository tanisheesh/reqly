// Serves the built site in public/ for the Playwright tests, the way Vercel does for this project:
// /path/ -> /path/index.html, /path -> 308 to /path/ (trailingSlash), unknown paths -> 404.html with
// status 404, and the response headers vercel.json sets (the CSP included), so the tests see what
// browsers get. No dependencies; Python's http.server refuses connections under parallel test load.
import { createReadStream, readFileSync, statSync } from "node:fs";
import { createServer } from "node:http";
import { dirname, extname, join, normalize, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve(process.argv[2] ?? "public");
const port = Number(process.argv[3] ?? 4173);

// vercel.json "headers": each source is a path-to-regexp pattern; the ones used here
// ("/(.*)", "/((?!docs/).*)", "/docs/(.*)") are valid JavaScript regular expressions as written.
const vercel = JSON.parse(readFileSync(join(dirname(fileURLToPath(import.meta.url)), "..", "vercel.json"), "utf8"));
const RULES = vercel.headers.map(({ source, headers }) => ({ pattern: new RegExp(`^${source}$`), headers }));

function vercelHeaders(pathname) {
  const out = {};
  for (const { pattern, headers } of RULES) {
    if (pattern.test(pathname)) for (const { key, value } of headers) out[key] = value;
  }
  return out;
}

const TYPES = {
  ".html": "text/html; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".json": "application/json",
  ".xml": "application/xml",
  ".txt": "text/plain; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".ico": "image/x-icon",
  ".woff2": "font/woff2",
};

function fileAt(path) {
  try {
    return statSync(path);
  } catch {
    return null;
  }
}

function send(res, status, path, pathname) {
  res.writeHead(status, { ...vercelHeaders(pathname), "Content-Type": TYPES[extname(path)] ?? "application/octet-stream" });
  createReadStream(path).pipe(res);
}

createServer((req, res) => {
  const url = new URL(req.url ?? "/", "http://localhost");
  let pathname;
  try {
    pathname = decodeURIComponent(url.pathname);
  } catch {
    res.writeHead(400).end();
    return;
  }
  const path = normalize(join(root, pathname));
  if (!path.startsWith(root)) {
    res.writeHead(403).end();
    return;
  }

  const stat = fileAt(path);
  if (stat?.isFile()) return send(res, 200, path, pathname);
  if (stat?.isDirectory()) {
    if (!pathname.endsWith("/")) {
      res.writeHead(308, { Location: `${pathname}/${url.search}` }).end();
      return;
    }
    const index = join(path, "index.html");
    if (fileAt(index)?.isFile()) return send(res, 200, index, pathname);
  }
  return send(res, 404, join(root, "404.html"), pathname);
}).listen(port, "127.0.0.1", () => console.log(`Serving ${root} on http://127.0.0.1:${port}`));
