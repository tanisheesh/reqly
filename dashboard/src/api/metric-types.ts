/** Shapes of the metrics, releases and weekly-report responses. */

export type TimeWindow = "1h" | "6h" | "24h" | "7d";

export interface LatencyPoint {
  bucket: string;
  request_count: number;
  p50_ms: number | null;
  p95_ms: number | null;
  p99_ms: number | null;
}

export interface ErrorRatePoint {
  bucket: string;
  request_count: number;
  error_count: number;
  error_rate: number;
}

export interface StatusDistributionPoint {
  status_code: number;
  count: number;
}

export interface TopRoute {
  route: string;
  request_count: number;
  p95_ms: number | null;
  error_rate: number | null;
}

export interface ReleaseMarker {
  release: string;
  first_seen_at: string;
}

export interface Release {
  release: string;
  first_seen_at: string;
  last_seen_at: string;
  environments: string[];
  request_count: number;
  error_rate: number | null;
  p95_ms: number | null;
}

export interface MetricsSummary {
  service_name: string;
  route: string | null;
  window: TimeWindow;
  latency: LatencyPoint[];
  error_rate: ErrorRatePoint[];
  status_distribution: StatusDistributionPoint[];
  top_routes: TopRoute[];
  request_rate: { requests_per_minute: number };
  releases?: ReleaseMarker[]; // collector >= 0.3
}

export interface Anomaly {
  route: string;
  day_of_week: string;
  hour_range: string;
  observed_error_rate: number;
  baseline_error_rate: number;
  observed_p95_ms: number;
  baseline_p95_ms: number;
  z_score: number;
  window_start?: string;
  release_context?: ReleaseContext | null;
  hints?: Hint[];
  affected_consumers?: AffectedConsumers;
  trace_ids?: string[]; // collector 0.14+: failed or slow requests of that hour
  trace_urls?: string[]; // with TRACE_URL_TEMPLATE
}

export interface AffectedConsumers {
  active: number;
  affected: number;
  top: { consumer_id: string; requests: number; errors: number }[];
}

export interface Hint {
  dimension: string;
  value: string;
  text: string;
}

export interface ReleaseStats {
  requests: number;
  error_rate: number | null;
  p95_ms: number | null;
}

export interface ReleaseContext {
  release: string;
  release_first_seen_at: string | null;
  is_new_release: boolean;
  previous_release?: string;
  before?: ReleaseStats;
  after?: ReleaseStats;
}

export interface InsightReport {
  service_name: string;
  week_start: string;
  anomalies_json: Anomaly[];
  report_text: string;
  generated_at?: string;
}
