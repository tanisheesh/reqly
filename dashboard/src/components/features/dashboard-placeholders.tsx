import { ReqlyIcon } from "../ui/reqly-icon";

/** Before a service is picked: what to do next. */
export function EmptyState() {
  return (
    <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-slate-800 py-20 text-center">
      <div className="mb-4 flex h-12 w-12 items-center justify-center rounded-full border border-slate-800 bg-slate-900">
        <ReqlyIcon size={22} />
      </div>
      <p className="mb-1 text-sm font-medium text-slate-300">No service selected</p>
      <p className="max-w-xs text-xs leading-relaxed text-slate-400">
        Pick a service from the dropdown above. If the list is empty, make sure the collector
        is running: <code className="rounded bg-slate-800 px-1 py-0.5 font-mono text-slate-400">docker compose up -d</code>
      </p>
    </div>
  );
}

/** While the first metrics load. */
export function LoadingState() {
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        {[1, 2, 3].map((i) => (
          <div key={i} className="h-[74px] animate-pulse rounded-lg bg-slate-900" />
        ))}
      </div>
      {[260, 260, 200].map((h, i) => (
        <div
          key={i}
          className="animate-pulse rounded-lg bg-slate-900"
          style={{ height: h }}
        />
      ))}
    </div>
  );
}
