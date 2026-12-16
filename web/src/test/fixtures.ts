import type { Issue, Overview } from "../types";

export const ISSUE: Issue = {
  id: 1, integration_id: "source-shop-marketplace", integration_name: "source_shop → marketplace",
  source_platform: "custom", destination_platform: "custom",
  issue_key: "SKU-1001|value_mismatch|SKU-1001-WHT.stock", sku: "SKU-1001", type: "value_mismatch",
  field: "stock", location: "SKU-1001-WHT.stock", severity: "critical", rule: "stock-out",
  detail: "stock differs for variant SKU-1001-WHT", source_value: 12, destination_value: 0,
  status: "open", first_seen: "2026-12-12T09:00:00+00:00", last_seen: "2026-12-12T09:05:00+00:00",
  resolved_at: null, occurrences: 2,
  explanation: { likely_cause: "The destination shows zero stock.", suggested_fix: "Re-send stock.",
    checks: ["Stock job log"], confidence: "medium" },
  explanation_source: "playbook",
};

export const PRICE_ISSUE: Issue = {
  ...ISSUE, id: 2, sku: "SKU-1002", field: "price", location: "price", severity: "high",
  issue_key: "SKU-1002|value_mismatch|price", detail: "price differs", source_value: "89.5",
  destination_value: "99.5",
};

export function makeOverview(over: Partial<Overview> = {}): Overview {
  return {
    generated_at: "2026-12-12T10:00:00+00:00",
    period_days: 7,
    monitoring: { scheduler_running: true, live_clients: 1 },
    kpis: {
      active_connections: { value: 3, added_in_period: 2, total: 3 },
      checks_today: { value: 248, yesterday: 210, change_pct: 18.1 },
      integrity_score: { value: 81.9, change_pp: 0.8 },
      issues_open: { value: 7, at_period_start: 11, change_pct: -36.4 },
    },
    checks_over_time: [
      { label: "Dec 11", start: "2026-12-11T00:00:00+00:00", passed: 20, failed: 3 },
      { label: "Dec 12", start: "2026-12-12T00:00:00+00:00", passed: 25, failed: 1 },
    ],
    connections: [{
      id: "shopify-allegro", name: "Shopify → Allegro", config_path: "c.yaml",
      source_platform: "shopify", destination_platform: "allegro",
      data_types: ["Products", "Inventory"], interval_minutes: 5, enabled: true,
      created_at: "2026-12-10T09:00:00+00:00", health: "warning", running: false,
      last_run: null, integrity_score: 81.9, open_issues: 7,
      open_by_severity: { critical: 1, high: 1, medium: 3, low: 2, info: 0 },
      next_check_at: null,
    }],
    recent_issues: [ISSUE, PRICE_ISSUE],
    ai_highlight: ISSUE,
    ...over,
  };
}
