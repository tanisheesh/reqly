import { Anomaly, ClientErrorAlertDetails, LlmCostAlertDetails, SloAlertDetails } from "../../api/client";
import { useAlerts } from "../../hooks/use-metrics";
import { AlertActions } from "./alert-actions";
import { TraceLinks } from "./trace-links";
import { formatMs, formatPercent, formatUsd } from "../../format";
import { isNotFound } from "../../error-text";
import { PanelError } from "../ui/panel-states";

export function AlertsBanner({ serviceName }: { serviceName: string }) {
  const { data, error, refetch } = useAlerts(serviceName);
  const alerts = data?.alerts ?? [];
  if (error && !isNotFound(error)) {
    return <PanelError title="Open alerts" error={error} onRetry={() => void refetch()} />;
  }
  if (alerts.length === 0) return null; // nothing open: no banner

  return (
    <div className="rounded-xl border border-red-500/25 bg-red-500/[0.06] px-5 py-4">
      <div className="mb-3 flex items-center gap-2">
        <span className="h-2 w-2 animate-pulse rounded-full bg-red-400" />
        <h3 className="text-[11px] font-semibold uppercase tracking-widest text-red-300">
          {alerts.length} open alert{alerts.length > 1 ? "s" : ""}
        </h3>
      </div>
      <ul className="space-y-3">
        {alerts.map((a) => {
          if (a.kind === "slo") {
            const s = a.details as SloAlertDetails;
            return (
              <li key={a.id} className="text-xs leading-relaxed">
                <span className="font-semibold text-slate-200">SLO {s.slo.name}</span>{" "}
                <span className="text-red-300">
                  {s.status.state === "fast_burn" ? "fast" : "slow"} burn — {s.status.burn_rates["1h"]}× (1h)
                </span>{" "}
                <span className="text-slate-400">
                  · {s.status.budget_remaining === null ? "—" : `${Math.max(0, s.status.budget_remaining * 100).toFixed(0)}%`} of budget left
                </span>
                <AlertActions alert={a} />
              </li>
            );
          }
          if (a.kind === "client_errors") {
            const c = a.details as ClientErrorAlertDetails;
            const others = c.statuses.filter((s) => s.status_code !== c.status_code);
            return (
              <li key={a.id} className="text-xs leading-relaxed">
                <div className="flex flex-wrap items-baseline gap-x-2">
                  <span className="font-mono font-semibold text-slate-200">{a.route}</span>
                  <span className="text-amber-300">{c.status_code} spike</span>
                  <span className="text-slate-400">
                    {formatPercent(c.observed_share)} of requests vs {formatPercent(c.baseline_share)} usual (
                    {c.observed_count.toLocaleString()} of {c.requests.toLocaleString()})
                  </span>
                  <span className="text-slate-400">since {new Date(a.first_hour).toLocaleString()}</span>
                </div>
                {others.length > 0 && (
                  <div className="text-slate-400">
                    also {others.map((s) => `${s.status_code} ${formatPercent(s.observed_share)}`).join(", ")}
                  </div>
                )}
                {c.release_context?.is_new_release && (
                  <div className="text-violet-300">
                    running new release <span className="font-mono">{c.release_context.release}</span>
                    {c.release_context.previous_release && <> (previous {c.release_context.previous_release})</>}
                  </div>
                )}
                <TraceLinks ids={c.trace_ids} urls={c.trace_urls} />
                <AlertActions alert={a} />
              </li>
            );
          }
          if (a.kind === "llm_cost") {
            const c = a.details as LlmCostAlertDetails;
            return (
              <li key={a.id} className="text-xs leading-relaxed">
                <div className="flex flex-wrap items-baseline gap-x-2">
                  <span className="font-mono font-semibold text-slate-200">{a.route}</span>
                  <span className="text-red-300">LLM cost spike</span>
                  <span className="text-slate-400">
                    {formatUsd(c.observed_cost_usd)} in an hour vs {formatUsd(c.baseline_cost_usd)} usual ·{" "}
                    {formatUsd(c.observed_cost_per_1k_requests)} vs {formatUsd(c.baseline_cost_per_1k_requests)} per 1k
                    requests
                  </span>
                  <span className="text-slate-400">since {new Date(a.first_hour).toLocaleString()}</span>
                </div>
                <div className="text-slate-400">
                  driven by {c.cause === "unit_cost" ? "cost per request" : "request volume"}
                </div>
                {c.drivers.slice(0, 3).map((d) => (
                  <div key={d.factor} className="text-amber-300/90">
                    {d.text}
                  </div>
                ))}
                {c.model_mix && <div className="text-violet-300">{c.model_mix.text.replace(/`/g, "")}</div>}
                <AlertActions alert={a} />
              </li>
            );
          }
          const d = a.details as Anomaly;
          const ctx = d.release_context;
          return (
            <li key={a.id} className="text-xs leading-relaxed">
              <div className="flex flex-wrap items-baseline gap-x-2">
                <span className="font-mono font-semibold text-slate-200">{a.route}</span>
                <span className="text-slate-400">
                  errors {formatPercent(d.observed_error_rate)} vs {formatPercent(d.baseline_error_rate)} usual · p95{" "}
                  {formatMs(d.observed_p95_ms)} vs {formatMs(d.baseline_p95_ms)} usual
                </span>
                <span className="text-slate-400">
                  since {new Date(a.first_hour).toLocaleString()} · last seen{" "}
                  {new Date(a.last_hour).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
                </span>
              </div>
              {ctx?.is_new_release && (
                <div className="text-violet-300">
                  running new release <span className="font-mono">{ctx.release}</span>
                  {ctx.previous_release && <> (previous {ctx.previous_release})</>}
                </div>
              )}
              {(d.hints ?? []).map((h) => (
                <div key={`${h.dimension}:${h.value}`} className="text-amber-300/90">
                  {h.text}
                </div>
              ))}
              {d.affected_consumers && d.affected_consumers.affected > 0 && (
                <div className="text-slate-400">
                  {d.affected_consumers.affected} of {d.affected_consumers.active} consumers got errors
                  {d.affected_consumers.top.length > 0 && (
                    <>
                      {" "}— most:{" "}
                      <span className="font-mono">
                        {d.affected_consumers.top.slice(0, 3).map((c) => `${c.consumer_id} (${c.errors})`).join(", ")}
                      </span>
                    </>
                  )}
                </div>
              )}
              <TraceLinks ids={d.trace_ids} urls={d.trace_urls} />
              <AlertActions alert={a} />
            </li>
          );
        })}
      </ul>
    </div>
  );
}
