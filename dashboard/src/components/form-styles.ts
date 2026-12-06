/** Shared form control styles for the settings and sign-in screens. */

export const inputCls =
  "rounded-md border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-200 placeholder:text-slate-500 focus:border-cyan-600/60 focus:outline-none";
export const buttonCls =
  "rounded-md bg-cyan-600/15 px-3 py-1.5 text-xs font-semibold text-cyan-300 ring-1 ring-cyan-600/30 hover:bg-cyan-600/25 disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cyan-400";
export const quietButtonCls =
  "rounded-md px-2 py-1 text-xs text-slate-400 ring-1 ring-slate-700 hover:text-slate-100 disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cyan-400";

/** A timestamp for a list row, or "never". */
export function formatWhen(iso: string | null): string {
  return iso ? new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "never";
}
