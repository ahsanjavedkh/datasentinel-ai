// Shapes returned by the DataSentinel dashboard API (src/datasentinel/monitor/api.py).

export type Severity = "critical" | "high" | "medium" | "low" | "info";
export type Health = "healthy" | "warning" | "failing" | "paused" | "pending";
export type RunStatus = "running" | "passed" | "failed" | "error";

export interface Explanation {
  likely_cause: string;
  suggested_fix: string;
  checks: string[];
  confidence: "low" | "medium" | "high";
  model?: string | null;
  note?: string | null;
  investigated_at?: string;
}

export interface Issue {
  id: number;
  integration_id: string;
  integration_name: string;
  source_platform: string;
  destination_platform: string;
  issue_key: string;
  sku: string | null;
  type: string;
  field: string | null;
  location: string;
  severity: Severity;
  rule: string | null;
  detail: string;
  source_value: unknown;
  destination_value: unknown;
  status: "open" | "resolved";
  first_seen: string;
  last_seen: string;
  resolved_at: string | null;
  occurrences: number;
  explanation: Explanation | null;
  explanation_source: "playbook" | "claude" | null;
}

export interface Run {
  id: number;
  integration_id: string;
  trigger: string;
  status: RunStatus;
  started_at: string;
  finished_at: string | null;
  duration_ms: number | null;
  error: string | null;
  discrepancies: number | null;
  integrity_score: number | null;
  new_issues: number | null;
  resolved_issues: number | null;
}

export interface Connection {
  id: string;
  name: string;
  config_path: string;
  source_platform: string;
  destination_platform: string;
  data_types: string[];
  interval_minutes: number;
  enabled: boolean;
  created_at: string;
  health: Health;
  running: boolean;
  last_run: Run | null;
  integrity_score: number | null;
  open_issues: number;
  open_by_severity: Record<Severity, number>;
  next_check_at: string | null;
}

export interface ChartPoint {
  label: string;
  start: string;
  passed: number;
  failed: number;
}

export interface Overview {
  generated_at: string;
  period_days: number;
  monitoring: { scheduler_running: boolean; live_clients: number };
  kpis: {
    active_connections: { value: number; added_in_period: number; total: number };
    checks_today: { value: number; yesterday: number; change_pct: number | null };
    integrity_score: { value: number | null; change_pp: number | null };
    issues_open: { value: number; at_period_start: number; change_pct: number | null };
  };
  checks_over_time: ChartPoint[];
  connections: Connection[];
  recent_issues: Issue[];
  ai_highlight: Issue | null;
}

export interface Notification {
  id: string;
  kind: "issue.new" | "issue.resolved" | "check.error";
  severity: Severity;
  at: string;
  title: string;
  message: string;
  integration: string;
  issue_id?: number;
  run_id?: number;
}

export interface SearchResults {
  integrations: Omit<Connection, "health" | "running" | "last_run" | "integrity_score" |
    "open_issues" | "open_by_severity" | "next_check_at">[];
  issues: Issue[];
}

// --- step 4 ---------------------------------------------------------------------

export interface RunListItem extends Run {
  integration_name: string | null;
  source_products: number | null;
  destination_products: number | null;
  matched: number | null;
  clean: number | null;
  severity_counts: Record<Severity, number>;
}

export interface ReportFinding {
  sku: string | null;
  type: string;
  field: string | null;
  variant_sku: string | null;
  severity: Severity;
  detail: string;
  rule: string;
  suppressed: boolean;
  source_value: unknown;
  destination_value: unknown;
}

export interface RunDetail extends RunListItem {
  report: {
    summary: Record<string, number | Record<string, number>>;
    quality_gate: { verdict: string; fail_on: Severity; blocking: number;
                    highest_severity: Severity | null; suppressed: number };
    discrepancies: ReportFinding[];
    clean_skus: string[];
  } | null;
}

export interface RuleItem {
  name: string;
  description?: string | null;
  types?: string[];
  fields?: string[];
  skus?: string[];
  level?: "any" | "product" | "variant";
  min_abs_diff?: string | null;
  max_abs_diff?: string | null;
  min_pct_diff?: string | null;
  max_pct_diff?: string | null;
  became_zero?: boolean;
  severity?: Severity | null;
  suppress?: boolean;
}

export interface RulesSettings {
  id: string;
  managed: boolean;
  fields: string[];
  rules: { fail_on: Severity; type_severity: Record<string, Severity>; rules: RuleItem[] };
  investigation: { provider: "auto" | "claude" | "playbook"; min_severity: Severity };
}

export interface AppSettings {
  version: string;
  scheduler_running: boolean;
  database: string;
  env_file: string;
  connections_dir: string;
  ai: { key_env: string; key_set: boolean; model: string;
        connections: { id: string; name: string; provider: string | null }[] };
}
