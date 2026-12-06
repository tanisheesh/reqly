#!/bin/sh
# Vercel build for reqly.tanisheesh.in (project root directory: landing/).
# Output: public/ = the landing page at / and the docs site at /docs/.
set -eu

rm -rf public
mkdir -p public/privacy public/terms
cp index.html home.js home-base.css home-sections.css home-glass.css public/
# Site shell: legal pages, a real 404, crawler files and the social card
cp pages/privacy.html public/privacy/index.html
cp pages/terms.html public/terms/index.html
cp pages/404.html pages/pages.css pages/pages.js pages/robots.txt pages/llms.txt pages/og-image.png public/
# IndexNow key (a Vercel environment variable): served at /indexnow-key.txt for Bing and ChatGPT Search
if [ -n "${INDEXNOW_KEY:-}" ]; then
  printf '%s' "$INDEXNOW_KEY" > public/indexnow-key.txt
fi

PY="$(command -v python3 || command -v python)"
echo "Using $PY ($("$PY" --version 2>&1))"

# The docs tools go into /tmp, not the project; no virtualenv needed.
"$PY" -m pip install --quiet --disable-pip-version-check --target /tmp/reqly-docs-deps -r requirements-docs.txt
# site_dir in mkdocs.yml is public/docs
PYTHONPATH=/tmp/reqly-docs-deps "$PY" -m zensical build --strict --clean -f mkdocs.yml

# /sitemap.xml: the landing pages plus every page of the docs sitemap Zensical just wrote
"$PY" - <<'PY'
import re
import subprocess
from pathlib import Path
from xml.sax.saxutils import escape

SITE = "https://reqly.tanisheesh.in"


def last_changed(path: str) -> str:
    """The last commit that touched `path` (YYYY-MM-DD); empty if git can't tell."""
    try:
        out = subprocess.run(["git", "log", "-1", "--format=%cs", "--", path], capture_output=True, text=True, timeout=10)
        return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


pages = [(f"{SITE}/", last_changed("index.html")),
         (f"{SITE}/privacy/", last_changed("pages/privacy.html")),
         (f"{SITE}/terms/", last_changed("pages/terms.html"))]
docs = Path("public/docs/sitemap.xml").read_text(encoding="utf-8")
for block in re.findall(r"<url>(.*?)</url>", docs, re.S):
    loc = re.search(r"<loc>\s*(.*?)\s*</loc>", block, re.S)
    mod = re.search(r"<lastmod>\s*(.*?)\s*</lastmod>", block, re.S)
    if loc:
        pages.append((loc.group(1), mod.group(1) if mod else ""))

lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
for loc, mod in pages:
    lines.append(f"  <url><loc>{escape(loc)}</loc>" + (f"<lastmod>{escape(mod)}</lastmod>" if mod else "") + "</url>")
lines.append("</urlset>")
Path("public/sitemap.xml").write_text("\n".join(lines) + "\n", encoding="utf-8")
print(f"sitemap.xml: {len(pages)} URLs")
PY
