# Accessibility Statement — Reqly

**Reqly** aims to be usable by everyone, including people navigating with keyboards, screen readers, zoom, or reduced-motion preferences. This covers the website ([reqly.tanisheesh.in](https://reqly.tanisheesh.in)), the documentation site ([reqly.tanisheesh.in/docs](https://reqly.tanisheesh.in/docs/)) and the dashboard that ships with every collector.

---

## Conformance Target

We aim to conform to **WCAG 2.1 Level AA** across the website, the docs and the dashboard's core workflows (sign in, pick a service and time range, read metrics, alerts and SLOs, Ask Reqly, settings). Reqly does not meet that target everywhere yet; the gaps are listed below.

---

## Supported Environments

| Category | Supported Targets |
|---|---|
| **Desktop Browsers** | Latest Chromium (Chrome / Edge), Firefox, and Safari (`1280px+`) |
| **Mobile Viewports** | Modern iOS Safari and Android Chrome (`375px+`) for the website and docs |
| **Input & Navigation** | Keyboard navigation (`Tab`, `Shift+Tab`, `Enter`, `Space`) through native links, buttons and form controls |
| **Assistive Technology** | Semantic HTML landmarks and headings on the website and docs; native form controls in the dashboard |

---

## Built-In Practices & Testing

- **Native controls first:** the dashboard uses real `<button>`, `<select>`, `<input>` and `<a>` elements rather than clickable `<div>`s, so they are reachable by keyboard and announced by screen readers.
- **Data in text, not only charts:** top routes, releases, consumers, LLM cost and alerts are HTML tables and lists, so their values are readable without the charts.
- **Docs site:** built with Zensical (Material for MkDocs lineage): skip link, landmarks, keyboard search and a light/dark palette.
- **Automated verification:** none yet. Accessibility is checked by hand with the keyboard and browser dev tools; adding automated checks (axe) is on the list below.

---

## Known Limitations

| Area | Limitation | Planned Mitigation / Workaround |
|---|---|---|
| Dashboard charts (latency, error rate, status codes) | Recharts SVG charts can't be read point by point by screen readers | Only partly covered: the top-routes and releases tables give per-route and per-release p95 and error rate, but p50/p99, the values over time and status-code counts are only in the charts until a data-table view per chart lands |
| Dashboard focus styles | No custom `focus-visible` ring; focus relies on the browser default, which can be faint on the dark theme | Add a high-contrast `focus-visible` style to the dashboard |
| Dashboard ARIA | Few `aria-*` attributes: icon-only controls and live status changes (alerts loading, Ask Reqly answers) aren't announced | Label icon-only controls and add `aria-live="polite"` regions for async results |
| Dashboard on small screens | Built for desktop; dense tables need horizontal scrolling below ~`768px` | The website and docs are responsive; the dashboard is a desktop tool |
| Automated checks | No axe / Playwright accessibility tests in CI | Add `@axe-core/playwright` checks at `375px` and `1280px` |

---

## Reporting Accessibility Barriers

If you encounter an accessibility barrier on **Reqly**, please let us know so we can fix it:

1. **GitHub Issue:** [Open a bug report](https://github.com/tanisheesh/reqly/issues/new?template=bug_report.yml) mentioning the page URL, browser/assistive tech used, and the barrier encountered.
2. **Email:** [hi@tanisheesh.in](mailto:hi@tanisheesh.in) with the subject `Accessibility: Reqly`.

We aim to acknowledge accessibility reports within **5 business days** and prioritize fixes that block core navigation or content access.

---

<div align="center">

<h3>Tanish Poddar</h3>

<a href="https://tanisheesh.in"><img src="https://img.shields.io/badge/Website-tanisheesh.in-111111?style=flat-square&logo=googlechrome&logoColor=white" alt="Website"></a>
<a href="https://linkedin.com/in/tanisheesh"><img src="https://img.shields.io/badge/LinkedIn-tanisheesh-0A66C2?style=flat-square" alt="LinkedIn"></a>
<a href="https://github.com/tanisheesh"><img src="https://img.shields.io/badge/GitHub-tanisheesh-181717?style=flat-square&logo=github&logoColor=white" alt="GitHub"></a>
<a href="mailto:hi@tanisheesh.in"><img src="https://img.shields.io/badge/Email-hi%40tanisheesh.in-EA4335?style=flat-square&logo=gmail&logoColor=white" alt="Email"></a>

</div>
