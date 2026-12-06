/** The collector's read API for the dashboard. Types and the auth, project
 * and account calls live next to this file; they're re-exported here. */
import type { Alert, AlertMute, Slo } from "./alert-types";
import { callJSON } from "./http";
import type { InsightReport, MetricsSummary, Release, TimeWindow } from "./metric-types";
import type { AskAnswer, ConsumersReport, DriftReport, LlmUsageReport, UsageWindow } from "./usage-types";

export * from "./alert-types";
export { authApi } from "./auth-api";
export type { AuthConfig, LoginResult } from "./auth-api";
export { COLLECTOR_URL, HttpError } from "./http";
export * from "./metric-types";
export { accountApi, projectsApi } from "./projects";
export type { ApiKey, KeyScope, Member, Project } from "./projects";
export * from "./usage-types";

export const api = {
  listServices: () => callJSON<{ services: string[] }>("GET", "/v1/services"),

  listRoutes: (serviceName: string) =>
    callJSON<{ routes: string[] }>("GET", `/v1/services/${encodeURIComponent(serviceName)}/routes`),

  listEnvironments: (serviceName: string) =>
    callJSON<{ environments: string[] }>("GET", `/v1/services/${encodeURIComponent(serviceName)}/environments`),

  getMetricsSummary: (
    serviceName: string, route: string | null, window: TimeWindow, environment: string | null = null,
  ) => {
    const params = new URLSearchParams({ service_name: serviceName, window });
    if (route) params.set("route", route);
    if (environment) params.set("environment", environment);
    return callJSON<MetricsSummary>("GET", `/v1/metrics/summary?${params.toString()}`);
  },

  listReleases: (serviceName: string) =>
    callJSON<{ releases: Release[] }>("GET", `/v1/services/${encodeURIComponent(serviceName)}/releases`),

  listSlos: (serviceName: string) =>
    callJSON<{ slos: Slo[] }>("GET", `/v1/slos?service_name=${encodeURIComponent(serviceName)}`),

  getConsumers: (serviceName: string, window: UsageWindow) =>
    callJSON<ConsumersReport>("GET", `/v1/services/${encodeURIComponent(serviceName)}/consumers?window=${window}`),

  getLlmUsage: (serviceName: string, window: UsageWindow) =>
    callJSON<LlmUsageReport>("GET", `/v1/services/${encodeURIComponent(serviceName)}/llm-usage?window=${window}`),

  getApiDrift: (serviceName: string) =>
    callJSON<DriftReport>("GET", `/v1/services/${encodeURIComponent(serviceName)}/openapi/drift`),

  listAlerts: (serviceName: string) =>
    callJSON<{ alerts: Alert[] }>("GET", `/v1/alerts?service_name=${encodeURIComponent(serviceName)}`),

  acknowledgeAlert: (alertId: number) =>
    callJSON<{ acknowledged_at: string; acknowledged_by: string }>("POST", `/v1/alerts/${alertId}/acknowledge`),

  silenceAlert: (alertId: number, hours: number) =>
    callJSON<{ silenced_until: string | null }>("POST", `/v1/alerts/${alertId}/silence`, { hours }),

  muteAlerts: (serviceName: string, route: string | null, hours: number, reason?: string) =>
    callJSON<AlertMute>("POST", "/v1/alert-mutes", { service_name: serviceName, route, hours, reason }),

  getLatestInsight: (serviceName: string) =>
    callJSON<InsightReport>("GET", `/v1/insights/latest?service_name=${encodeURIComponent(serviceName)}`),

  ask: (serviceName: string, question: string) =>
    callJSON<AskAnswer>("POST", "/v1/ask", { service_name: serviceName, question }),

  generateInsight: (serviceName: string) =>
    callJSON<InsightReport>("POST", `/v1/insights/generate?service_name=${encodeURIComponent(serviceName)}`),
};
