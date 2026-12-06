// serve.json for the dashboard image: single-page rewrites, never-cached shell
// and config.js, immutable assets, and security headers whose CSP lets the
// page call only its own origin and the configured collector.

/** The origin of a collector URL, or null when it isn't an http(s) URL. */
export function collectorOrigin(url) {
  try {
    const { origin, protocol } = new URL(url);
    return protocol === "http:" || protocol === "https:" ? origin : null;
  } catch {
    return null;
  }
}

export function contentSecurityPolicy(collectorUrl) {
  const origin = collectorOrigin(collectorUrl ?? "");
  const connect = origin ? `'self' ${origin}` : "'self'";
  return [
    "default-src 'self'",
    "script-src 'self'",
    // Recharts sets inline style attributes.
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data:",
    "font-src 'self'",
    `connect-src ${connect}`,
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");
}

export function serveConfig(collectorUrl) {
  const header = (key, value) => ({ key, value });
  return {
    rewrites: [{ source: "**", destination: "/index.html" }],
    headers: [
      {
        source: "**",
        headers: [
          header("Content-Security-Policy", contentSecurityPolicy(collectorUrl)),
          header("X-Content-Type-Options", "nosniff"),
          header("X-Frame-Options", "DENY"),
          header("Referrer-Policy", "strict-origin-when-cross-origin"),
          header("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()"),
          header("X-Robots-Tag", "noindex, nofollow"),
          header("Cache-Control", "no-cache"),
        ],
      },
      // Vite fingerprints everything under assets/, so it never changes.
      { source: "assets/**", headers: [header("Cache-Control", "public, max-age=31536000, immutable")] },
    ],
  };
}
