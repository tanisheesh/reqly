import { COLLECTOR_URL } from "../../api/client";
import { STATUS_URL } from "../../api/status";
import { useCollectorStatus } from "../../hooks/use-collector-status";

const SITE = "https://reqly.tanisheesh.in";
// Once, at load: the copyright year.
const YEAR = new Date().getFullYear();
const linkCls =
  "rounded-sm transition-colors hover:text-slate-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cyan-400";

const STATUS = {
  checking: { dot: "bg-slate-400", label: "Checking status..." },
  ok: { dot: "bg-emerald-500", label: "All Systems Functional" },
  degraded: { dot: "bg-amber-500", label: "System Degraded" },
} as const;

function Dot() {
  return (
    <span aria-hidden="true" className="text-slate-400">
      ·
    </span>
  );
}

/** The portfolio footer: year, author, live collector status, legal and support links. */
export function SiteFooter() {
  const { data } = useCollectorStatus();
  const status = STATUS[data ?? "checking"];
  const external = { target: "_blank", rel: "noopener noreferrer" } as const;

  return (
    <footer className="mt-6 border-t border-slate-800/60 px-4 py-5 text-xs text-slate-400 sm:px-6">
      <div className="mx-auto flex max-w-screen-xl flex-col items-center justify-between gap-3 sm:flex-row">
        <p className="text-center sm:text-left">
          © {YEAR} |{" "}
          <a href="https://tanisheesh.in" {...external} className={`font-medium text-slate-200 ${linkCls}`}>
            Tanish Poddar
          </a>{" "}
          — crafted with{" "}
          <span aria-hidden="true" className="text-red-500">
            ❤
          </span>
        </p>
        <nav aria-label="Footer links and system status" className="flex flex-wrap items-center justify-center gap-x-3 gap-y-2">
          <a href={STATUS_URL} {...external} aria-live="polite" className={`inline-flex items-center gap-2 ${linkCls}`}>
            <span aria-hidden="true" className={`inline-block h-2 w-2 rounded-full ${status.dot}`} />
            <span>{status.label}</span>
          </a>
          <Dot />
          <a href={`${COLLECTOR_URL}/docs`} {...external} className={linkCls}>
            API Docs
          </a>
          <Dot />
          <a href={`${SITE}/privacy/`} {...external} className={linkCls}>
            Privacy
          </a>
          <Dot />
          <a href={`${SITE}/terms/`} {...external} className={linkCls}>
            Terms
          </a>
          <Dot />
          <a href="https://github.com/sponsors/tanisheesh" {...external} className={`inline-flex items-center gap-1 ${linkCls}`}>
            <span aria-hidden="true" className="text-red-400">
              ♥
            </span>
            <span>Sponsor</span>
          </a>
          <Dot />
          <a href="https://buymeacoffee.com/tanisheesh" {...external} className={linkCls}>
            Buy Me a Coffee
          </a>
          <Dot />
          <a href="https://github.com/tanisheesh/reqly" {...external} className={linkCls}>
            GitHub
          </a>
        </nav>
      </div>
    </footer>
  );
}
