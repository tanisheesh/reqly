import { useState } from "react";
import { TimeWindow } from "../api/client";
import { SessionUser } from "../api/auth";
import { AccountMenu } from "../components/features/account-menu";
import { AlertsBanner } from "../components/features/alerts-banner";
import { ApiSurfacePanel } from "../components/features/api-surface-panel";
import { AskPanel } from "../components/features/ask-panel";
import { ConsumersPanel } from "../components/features/consumers-panel";
import { EmptyState, LoadingState } from "../components/features/dashboard-placeholders";
import { ErrorRateChart } from "../components/features/error-rate-chart";
import { InsightsPanel } from "../components/features/insights-panel";
import { KpiTile } from "../components/ui/kpi-tile";
import { LatencyChart } from "../components/features/latency-chart";
import { LlmCostPanel } from "../components/features/llm-cost-panel";
import { PanelError } from "../components/ui/panel-states";
import { ReleasesTable } from "../components/features/releases-table";
import { ReqlyIcon } from "../components/ui/reqly-icon";
import { ServiceSelector } from "../components/features/service-selector";
import { SiteFooter } from "../components/features/site-footer";
import { SloPanel } from "../components/features/slo-panel";
import { StatusDistributionChart } from "../components/features/status-distribution-chart";
import { TimeRangePicker } from "../components/features/time-range-picker";
import { TopRoutesTable } from "../components/features/top-routes-table";
import { isHighErrorRate } from "../format";
import { useEnvironments, useMetricsSummary, useProjects } from "../hooks/use-metrics";
import { SettingsPage } from "./settings-page";

export function Dashboard({
  user = null,
  onSignIn,
  onSignOut = () => {},
}: {
  user?: SessionUser | null;
  onSignIn?: () => void;
  onSignOut?: () => void;
} = {}) {
  const [serviceName, setServiceName] = useState<string | null>(null);
  const [route, setRoute] = useState<string | null>(null);
  const [environment, setEnvironment] = useState<string | null>(null);
  const { data: environmentsData } = useEnvironments(serviceName);
  const environments = environmentsData?.environments ?? [];
  const [timeWindow, setWindowValue] = useState<TimeWindow>("1h");
  const [requestedView, setView] = useState<"dashboard" | "settings">("dashboard");
  // Settings need a signed-in user; signing out there lands on the dashboard.
  const view = user ? requestedView : "dashboard";
  const [projectId, setProjectId] = useState<number | null>(null);
  const { data: projectsData } = useProjects();
  const projects = projectsData?.projects ?? [];
  const project = projects.find((p) => p.id === projectId) ?? null;

  const { data: summary, isLoading, error: summaryError, refetch } = useMetricsSummary(
    serviceName, route, timeWindow, environment && environments.includes(environment) ? environment : null,
  );

  const latestP95 = summary?.latency.at(-1)?.p95_ms?.toFixed(0) ?? null;
  const lastErrPoint = summary?.error_rate.at(-1);
  const latestErrPct =
    typeof lastErrPoint?.error_rate === "number"
      ? (lastErrPoint.error_rate * 100).toFixed(2)
      : null;
  const errColor = isHighErrorRate(lastErrPoint?.error_rate) ? "red" : "green";

  return (
    <div className="flex min-h-screen flex-col bg-slate-950">
      {/* ── Sticky header ── */}
      <header className="sticky top-0 z-20 border-b border-slate-800/70 bg-slate-950/90 backdrop-blur-md">
        <div className="mx-auto flex max-w-screen-xl items-center gap-4 px-4 py-3 sm:px-6">
          {/* Logo */}
          <button
            type="button"
            aria-label="Reqly: back to the service picker"
            onClick={() => { setServiceName(null); setRoute(null); setEnvironment(null); }}
            className="flex shrink-0 items-center gap-2 rounded-md text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-cyan-400"
          >
            <ReqlyIcon size={20} />
            <span className="text-[15px] font-semibold tracking-tight">Reqly</span>
          </button>

          {/* Divider */}
          <span className="hidden h-5 w-px bg-slate-800 sm:block" />

          {/* Service name breadcrumb */}
          {serviceName && (
            <span className="hidden truncate font-mono text-xs text-slate-400 sm:block">
              {serviceName}{route ? ` · ${route}` : ""}
            </span>
          )}

          {/* Spacer */}
          <div className="flex-1" />

          {/* Controls */}
          <div className="flex flex-wrap items-center justify-end gap-3">
            {view === "dashboard" && projects.length > 1 && (
              <select
                aria-label="Project"
                value={projectId ?? ""}
                onChange={(e) => {
                  setProjectId(e.target.value ? Number(e.target.value) : null);
                  setServiceName(null);
                  setRoute(null);
                  setEnvironment(null);
                }}
                className="h-8 rounded-md border border-slate-700 bg-slate-900 px-2.5 text-xs font-medium text-slate-200 focus:border-cyan-600 focus:outline-none"
              >
                <option value="">All projects</option>
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>{p.name}</option>
                ))}
              </select>
            )}
            {view === "dashboard" && (
              <>
                <ServiceSelector
                  serviceName={serviceName}
                  route={route}
                  onServiceChange={(s) => { setServiceName(s); setRoute(null); setEnvironment(null); }}
                  onRouteChange={setRoute}
                  onlyServices={project?.services ?? null}
                />
                {environments.length > 0 && (
                  <select
                    aria-label="Environment"
                    value={environment ?? ""}
                    onChange={(e) => setEnvironment(e.target.value || null)}
                    className="h-8 rounded-md border border-slate-700 bg-slate-900 px-2.5 text-xs font-medium text-slate-200 focus:border-cyan-600 focus:outline-none"
                  >
                    <option value="">All environments</option>
                    {environments.map((env) => (
                      <option key={env} value={env}>{env}</option>
                    ))}
                  </select>
                )}
                <TimeRangePicker value={timeWindow} onChange={setWindowValue} />
              </>
            )}
            <AccountMenu user={user} onSignIn={onSignIn} onSignOut={onSignOut} onSettings={() => setView("settings")} />
          </div>
        </div>
      </header>

      {/* ── Main content ── */}
      <main className="mx-auto w-full max-w-screen-xl flex-1 px-4 py-6 sm:px-6">
        {view === "settings" && user && <SettingsPage user={user} onBack={() => setView("dashboard")} />}
        {view === "dashboard" && (<>
        {!serviceName && <EmptyState />}
        {serviceName && isLoading && <LoadingState />}
        {serviceName && summaryError && !summary && (
          <PanelError title="Metrics" error={summaryError} onRetry={() => void refetch()} />
        )}

        {serviceName && summary && (
          <div className="space-y-4">
            {/* Open alerts from the hourly check (hidden when none) */}
            <AlertsBanner serviceName={serviceName} />

            {/* KPI strip */}
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
              <KpiTile
                label="Requests / min"
                value={summary.request_rate.requests_per_minute}
                color="cyan"
              />
              <KpiTile
                label="p95 latency"
                value={latestP95}
                unit="ms"
                color="amber"
              />
              <KpiTile
                // The 1h window reads raw events in 5-minute buckets; longer
                // windows read the hourly aggregate, whose newest bucket is
                // the last completed hour -- so don't call it "now".
                label={timeWindow === "1h" ? "Error rate (5 min)" : "Error rate (last full hour)"}
                value={latestErrPct}
                unit="%"
                color={errColor}
              />
            </div>

            {/* SLOs (hidden when none are defined) */}
            <SloPanel serviceName={serviceName} />

            {/* Latency — full width */}
            <LatencyChart data={summary.latency} releases={summary.releases} />

            {/* Error rate + Status side by side */}
            <div className="grid gap-4 lg:grid-cols-3">
              <div className="lg:col-span-2">
                <ErrorRateChart data={summary.error_rate} releases={summary.releases} />
              </div>
              <div className="lg:col-span-1">
                <StatusDistributionChart data={summary.status_distribution} />
              </div>
            </div>

            {/* Top routes table */}
            <TopRoutesTable data={summary.top_routes} />

            {/* Releases (deploy history + per-release health) */}
            <ReleasesTable serviceName={serviceName} />

            {/* Consumers and LLM cost (each hidden until the SDK sends that data) */}
            <div className="grid grid-cols-1 gap-4 empty:hidden xl:grid-cols-2">
              <ConsumersPanel key={`c-${serviceName}`} serviceName={serviceName} />
              <LlmCostPanel key={`l-${serviceName}`} serviceName={serviceName} />
            </div>

            {/* OpenAPI spec vs traffic (hidden when no spec is uploaded) */}
            <ApiSurfacePanel serviceName={serviceName} />

            {/* Ask Reqly (natural-language questions) */}
            <AskPanel key={serviceName} serviceName={serviceName} />

            {/* AI Insights */}
            <InsightsPanel serviceName={serviceName} />
          </div>
        )}
        </>)}
      </main>

      <SiteFooter />
    </div>
  );
}
