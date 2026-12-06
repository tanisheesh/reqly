/** Shapes of alerts, SLOs and alert mutes. */
import type { Anomaly, ReleaseContext } from "./metric-types";

export interface SloStatus {
  state: "ok" | "slow_burn" | "fast_burn" | "budget_exhausted" | "no_data";
  sli: number | null;
  total: number;
  bad: number;
  budget_remaining: number | null;
  burn_rates: Record<"5m" | "30m" | "1h" | "6h", number>;
  window_days_covered: number;
}

export interface Slo {
  id: number;
  service_name: string;
  name: string;
  route: string | null;
  objective: "availability" | "latency";
  target: number;
  latency_threshold_ms: number | null;
  window_days: number;
  status: SloStatus;
}

export interface SloAlertDetails {
  kind: "slo";
  slo: Omit<Slo, "status">;
  status: SloStatus;
}

export interface LlmCostDriver {
  factor: "requests" | "llm_share" | "tokens_per_call" | "usd_per_1m_tokens";
  before: number;
  after: number;
  ratio: number | null;
  text: string;
}

export interface LlmCostAlertDetails {
  kind: "llm_cost";
  route: string;
  cause: "unit_cost" | "volume";
  window_start: string;
  day_of_week: string;
  hour_range: string;
  observed_cost_usd: number;
  baseline_cost_usd: number;
  extra_cost_usd: number;
  observed_cost_per_1k_requests: number;
  baseline_cost_per_1k_requests: number;
  requests: number;
  baseline_requests: number;
  drivers: LlmCostDriver[];
  model_mix: { model: string; share: number; usual_model: string | null; text: string } | null;
}

export interface Alert {
  id: number;
  kind?: "anomaly" | "slo" | "llm_cost" | "client_errors";
  service_name: string;
  route: string;
  opened_at: string;
  first_hour: string;
  last_hour: string;
  resolved_at: string | null;
  details: Anomaly | SloAlertDetails | LlmCostAlertDetails | ClientErrorAlertDetails;
  // collector 0.14+: on-call state (notifications only; the alert stays open)
  acknowledged_at?: string | null;
  acknowledged_by?: string | null;
  silenced_until?: string | null;
  silenced?: boolean; // silenced_until is still ahead (worked out by the collector)
  muted?: boolean;
}

export interface ClientErrorStatus {
  status_code: number;
  observed_count: number;
  expected_count: number;
  observed_share: number;
  baseline_share: number;
  z_score: number;
}

/** A 401/403/422/429 wave on a route (collector 0.14+). */
export interface ClientErrorAlertDetails extends ClientErrorStatus {
  kind: "client_errors";
  route: string;
  requests: number;
  statuses: ClientErrorStatus[];
  day_of_week: string;
  hour_range: string;
  release_context?: ReleaseContext | null;
  trace_ids?: string[];
  trace_urls?: string[];
}

export interface AlertMute {
  id: number;
  service_name: string;
  route: string | null;
  kind: string | null;
  muted_until: string;
  reason: string | null;
  created_by: string | null;
}
