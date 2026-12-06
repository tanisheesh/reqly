import { Component, ErrorInfo, ReactNode } from "react";

import { ReqlyIcon } from "./reqly-icon";

const buttonCls =
  "rounded-md bg-cyan-600/15 px-4 py-2 text-sm font-semibold text-cyan-300 ring-1 ring-cyan-600/30 hover:bg-cyan-600/25 " +
  "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cyan-400";

/** Catches a render crash anywhere below it and offers a reload instead of a blank page. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError(): { failed: boolean } {
    return { failed: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    // The browser console is the only log a static dashboard has.
    console.error("Reqly dashboard crashed", error, info.componentStack);
  }

  render(): ReactNode {
    if (!this.state.failed) return this.props.children;
    return (
      <main className="flex min-h-screen flex-col items-center justify-center gap-4 bg-slate-950 px-4 text-center">
        <ReqlyIcon size={28} />
        <h1 className="text-lg font-semibold text-slate-100">Something broke on this page</h1>
        <p className="max-w-sm text-sm text-slate-400">
          Your data is safe on the collector. Reload to try again; if it keeps happening, the browser console has the details.
        </p>
        <button type="button" onClick={() => window.location.reload()} className={buttonCls}>
          Reload
        </button>
      </main>
    );
  }
}
