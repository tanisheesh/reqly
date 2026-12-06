/** Shapes of API drift, consumers, LLM usage and Ask Reqly answers. */

export interface DriftOperation {
  method: string;
  path: string;
  operation_id?: string;
  summary?: string;
  deprecated?: boolean;
}

export interface UndocumentedRoute {
  method: string;
  route: string;
  requests: number;
  error_rate: number | null;
  last_seen: string;
}

export interface DriftReport {
  service_name: string;
  spec: { title: string | null; version: string | null; base_path: string; uploaded_at: string };
  window_days: number;
  operations: number;
  documented_in_use: number;
  coverage: number | null;
  total_requests: number;
  undocumented_requests: number;
  unmatched_requests: number;
  undocumented: UndocumentedRoute[];
  dead: DriftOperation[];
  deprecated_in_use: (DriftOperation & {
    requests: number;
    last_seen: string;
    routes: string[];
    consumers?: { consumer_id: string; requests: number; last_seen: string }[];
  })[];
}

export type UsageWindow = "24h" | "7d" | "30d";

export interface ConsumerRow {
  consumer_id: string;
  requests: number;
  share_of_requests: number | null;
  errors: number;
  error_rate: number | null;
  routes: number;
  p95_ms: number | null;
  last_seen: string;
}

export interface ConsumersReport {
  window: UsageWindow;
  requests: number;
  requests_with_consumer: number;
  consumers: number;
  top: ConsumerRow[];
}

export interface LlmModelUsage {
  model: string;
  priced_as: string | null;
  llm_requests: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number | null;
}

export interface LlmRouteUsage {
  route: string;
  requests: number;
  llm_requests: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  cost_per_1k_requests: number;
  tokens_per_llm_request: number;
  models: LlmModelUsage[];
}

export interface LlmUsageReport {
  window: UsageWindow;
  totals: { requests: number; llm_requests: number; input_tokens: number; output_tokens: number; cost_usd: number };
  routes: LlmRouteUsage[];
  daily: { day: string; cost_usd: number }[];
  unpriced_models: { model: string; tokens: number }[];
  prices_as_of: string | null;
}

export interface AskStep {
  tool: string;
  arguments: Record<string, unknown>;
  result: Record<string, unknown>;
}

export interface AskAnswer {
  answer: string;
  steps: AskStep[];
  model: string;
  unverified_numbers?: string[]; // numbers in the answer not found in any tool result
}
