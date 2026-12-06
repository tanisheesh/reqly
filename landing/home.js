// reqly.tanisheesh.in home page behaviour (served as /home.js, loaded with defer).
/* ── liquid glass: Chromium can refract the backdrop through the SVG filter ── */
if (navigator.userAgentData?.brands?.some(b => /Chromium/.test(b.brand))) {
  document.documentElement.classList.add('refract');
}

/* ── year ── */
const y = new Date().getFullYear();
document.querySelectorAll('.year').forEach(el => { el.textContent = y; });

/* ── system status (toolkit footer): the demo collector's readiness, which also checks its
      database. Checking, then "All Systems Functional" on a ready answer within 5 s; anything else,
      a sleeping free-tier instance included, is "System Degraded". ── */
(async () => {
  const el = document.getElementById('demo-status');
  if (!el) return;
  const text = el.querySelector('.status-text');
  let ready = false;
  try {
    const res = await fetch(el.href, { cache: 'no-store', signal: AbortSignal.timeout(5000) });
    const body = res.ok ? await res.json() : null;
    ready = body?.status === 'ready';
  } catch {
    ready = false;
  }
  el.classList.add(ready ? 'up' : 'down');
  text.textContent = ready ? 'All Systems Functional' : 'System Degraded';
})();

/* ── the developer guide moved to /docs/; keep old #developers / #dev-* links working ── */
const moved = {
  '#developers': 'quickstart/', '#dev-prereq': 'quickstart/', '#dev-run': 'quickstart/',
  '#dev-python': 'instrument/python/', '#dev-node': 'instrument/node/',
  '#dev-otel': 'instrument/opentelemetry/', '#dev-config': 'instrument/python/#configuration',
  '#dev-depth': 'features/consumers/', '#dev-teams': 'self-hosting/access/',
  '#dev-deploy': 'self-hosting/deploy/', '#dev-structure': '',
};
if (location.hash in moved) location.replace('/docs/' + moved[location.hash]);

/* ── code tabs ── */
document.querySelectorAll('[data-tabs]').forEach(box => {
  const tabs = box.querySelectorAll('[data-tab]');
  tabs.forEach(tab => tab.addEventListener('click', () => {
    tabs.forEach(t => t.classList.toggle('active', t === tab));
    box.querySelectorAll('[data-panel]').forEach(p => { p.hidden = p.dataset.panel !== tab.dataset.tab; });
  }));
});

/* ── sparkline bars of the example panel ── */
const sparklineEl = document.getElementById('sparkline');
[40, 55, 45, 70, 60, 80, 65, 90, 75, 85, 70, 95, 80, 75, 88].forEach((h, i) => {
  const bar = document.createElement('div');
  bar.className = 'mp-spark-bar' + (i >= 12 ? ' hi' : '');
  bar.style.height = h + '%';
  sparklineEl.appendChild(bar);
});

