import { useState } from "react";
import { useGenerateInsight, useLatestInsight } from "../hooks/use-insights";
import { Card } from "./card";
import { formatMs, formatPercent } from "../format";
import { HttpError, ReleaseContext } from "../api/client";

function describeError(error: unknown): string {
  if (error instanceof HttpError && error.status === 401) {
    return "The collector rejected the dashboard's read key (401). Check VITE_READ_KEY.";
  }
  if (error instanceof HttpError && error.status === 429) {
    return "Rate limited — report generation is capped at 5 per minute. Try again shortly.";
  }
  return error instanceof Error ? error.message : "Unexpected error.";
}

function ReleaseCell({ context }: { context?: ReleaseContext | null }) {
  if (!context) return <span className="text-slate-600">—</span>;
  if (!context.is_new_release) {
    return <span className="font-mono text-slate-500">{context.release}</span>;
  }
  const before = context.before;
  const after = context.after;
  return (
    <span className="flex flex-col gap-0.5">
      <span className="flex items-center gap-1.5">
        <span className="font-mono text-violet-300">{context.release}</span>
        <span className="rounded bg-violet-500/15 px-1 py-px text-[10px] font-semibold text-violet-300 ring-1 ring-violet-500/30">
          new
        </span>
      </span>
      {before && after && (
        <span className="text-[11px] text-slate-500">
          vs {context.previous_release}: err {formatPercent(before.error_rate)} → {formatPercent(after.error_rate)}, p95{" "}
          {formatMs(before.p95_ms)} → {formatMs(after.p95_ms)}
        </span>
      )}
    </span>
  );
}

export function InsightsPanel({ serviceName }: { serviceName: string }) {
  const { data, isLoading, isError, error } = useLatestInsight(serviceName);
  const noReportYet = error instanceof HttpError && error.status === 404;
  const generate = useGenerateInsight(serviceName);
  const [showData, setShowData] = useState(false);

  const action = (
    <button
      onClick={() => generate.mutate()}
      disabled={generate.isPending}
      className="flex items-center gap-1.5 rounded-md bg-cyan-600/15 px-3 py-1 text-xs font-semibold text-cyan-400 ring-1 ring-cyan-600/30 transition-colors hover:bg-cyan-600/25 disabled:cursor-not-allowed disabled:opacity-50"
    >
      {generate.isPending ? (
        <>
          <span className="inline-block h-3 w-3 animate-spin rounded-full border border-current border-t-transparent" />
          Generating…
        </>
      ) : (
        "Regenerate"
      )}
    </button>
  );

  return (
    <Card title="AI Insights — weekly anomaly report" action={action}>
      {isLoading && (
        <div className="space-y-2">
          {[1, 2, 3].map((i) => (
            <div key={i} className="h-4 animate-pulse rounded bg-slate-800" style={{ width: `${85 - i * 10}%` }} />
          ))}
        </div>
      )}

      {generate.isError && (
        <p className="mb-3 rounded-md border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-400">
          Couldn't generate a report: {describeError(generate.error)}
        </p>
      )}

      {isError && !isLoading && !noReportYet && (
        <p className="rounded-md border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-400">
          Couldn't load the latest report: {describeError(error)}
        </p>
      )}

      {noReportYet && !isLoading && (
        <div className="rounded-lg border border-dashed border-slate-800 py-8 text-center">
          <p className="mb-1 text-sm text-slate-400">No report yet for this service.</p>
          <p className="text-xs text-slate-600">
            Click Regenerate, or wait for the weekly run (Sunday 23:00 UTC).
          </p>
        </div>
      )}

      {data && (
        <div className="space-y-4">
          <p className="text-xs text-slate-600">
            Week of {data.week_start}
            {data.generated_at && (
              <> · generated {new Date(data.generated_at).toLocaleString()}</>
            )}
          </p>

          <div className="whitespace-pre-wrap text-sm leading-relaxed text-slate-300">
            {data.report_text}
          </div>

          {data.anomalies_json.length > 0 && (
            <div>
              <button
                onClick={() => setShowData((v) => !v)}
                className="text-xs font-medium text-cyan-500 hover:text-cyan-400 hover:underline"
              >
                {showData ? "Hide" : "Show"} anomaly data
              </button>

              {showData && (
                <div className="mt-3 overflow-x-auto">
                  <table className="w-full min-w-[980px] text-xs">
                    <thead>
                      <tr className="border-b border-slate-800 text-left text-slate-500">
                        <th className="pb-2 pr-4 font-semibold">Route</th>
                        <th className="pb-2 pr-4 font-semibold">When</th>
                        <th className="pb-2 pr-4 text-right font-semibold">Err (obs)</th>
                        <th className="pb-2 pr-4 text-right font-semibold">Err (base)</th>
                        <th className="pb-2 pr-4 text-right font-semibold">p95 (obs)</th>
                        <th className="pb-2 pr-4 text-right font-semibold">p95 (base)</th>
                        <th className="pb-2 pr-4 text-right font-semibold">z-score</th>
                        <th className="pb-2 pr-4 font-semibold">Release</th>
                        <th className="pb-2 font-semibold">Leads</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/60">
                      {data.anomalies_json.map((a, i) => (
                        <tr key={i} className="text-slate-400">
                          <td className="py-2 pr-4 font-mono text-slate-300">{a.route}</td>
                          <td className="py-2 pr-4">
                            {a.day_of_week} {a.hour_range}
                          </td>
                          <td className="py-2 pr-4 text-right tabular-nums text-red-400">
                            {formatPercent(a.observed_error_rate)}
                          </td>
                          <td className="py-2 pr-4 text-right tabular-nums">
                            {formatPercent(a.baseline_error_rate)}
                          </td>
                          <td className="py-2 pr-4 text-right tabular-nums text-red-400">
                            {formatMs(a.observed_p95_ms)}
                          </td>
                          <td className="py-2 pr-4 text-right tabular-nums">
                            {formatMs(a.baseline_p95_ms)}
                          </td>
                          <td className="py-2 pr-4 text-right tabular-nums font-medium text-amber-400">
                            {a.z_score.toFixed(2)}
                          </td>
                          <td className="py-2 pr-4">
                            <ReleaseCell context={a.release_context} />
                          </td>
                          <td className="py-2 text-[11px] text-amber-300/90">
                            {(a.hints ?? []).length === 0 ? (
                              <span className="text-slate-600">—</span>
                            ) : (
                              (a.hints ?? []).map((h) => <div key={`${h.dimension}:${h.value}`}>{h.text}</div>)
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </Card>
  );
}
