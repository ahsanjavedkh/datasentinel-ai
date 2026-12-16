// Step 4 pages against a fake API: Integrity Checks, Test Runs, Reports,
// AI Investigator and Settings.
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Layout } from "./App";
import { describeRule } from "./pages/Settings";
import { ISSUE, PRICE_ISSUE, makeOverview } from "./test/fixtures";
import { FakeEventSource } from "./test/setup";
import type { AppSettings, Issue, RulesSettings, RunDetail } from "./types";

type Call = { url: string; method: string; body: any };
let calls: Call[] = [];

const CONNECTION = makeOverview().connections[0];
const LOW: Issue = { ...PRICE_ISSUE, id: 3, sku: "SKU-1005", severity: "low", field: "brand",
                     location: "brand", detail: "brand differs", explanation: null };
const EXPLAINED: Issue = { ...PRICE_ISSUE, explanation_source: "playbook", explanation: {
  likely_cause: "Price feed rounding.", suggested_fix: "Re-send the price.", checks: [],
  confidence: "medium", investigated_at: "2026-12-12T09:00:00+00:00" } };
const RUN: RunDetail = {
  id: 7, integration_id: "shopify-allegro", integration_name: "Shopify → Allegro",
  trigger: "schedule", status: "failed", started_at: "2026-12-12T09:00:00+00:00",
  finished_at: "2026-12-12T09:00:01+00:00", duration_ms: 1234, error: null, discrepancies: 2,
  integrity_score: 81.9, new_issues: 1, resolved_issues: 0, source_products: 12,
  destination_products: 13, matched: 11, clean: 9,
  severity_counts: { critical: 1, high: 0, medium: 0, low: 1, info: 0 },
  report: {
    summary: {}, clean_skus: ["SKU-1007"],
    quality_gate: { verdict: "FAIL", fail_on: "high", blocking: 1, highest_severity: "critical",
                    suppressed: 0 },
    discrepancies: [
      { sku: "SKU-1002", type: "value_mismatch", field: "price", variant_sku: null,
        severity: "critical", detail: "price: source=89.5 destination=98.50", rule: "p",
        suppressed: false, source_value: "89.5", destination_value: "98.50" },
      { sku: "SKU-1005", type: "value_mismatch", field: "brand", variant_sku: null,
        severity: "low", detail: "brand differs", rule: "b", suppressed: false,
        source_value: "a", destination_value: "b" }],
  },
};
const ERROR_RUN = { ...RUN, id: 8, status: "error" as const, error: "connection refused",
                    report: null, discrepancies: null, integrity_score: null };
const SETTINGS: AppSettings = {
  version: "0.1.0", scheduler_running: true, database: "data/datasentinel.db",
  env_file: ".env", connections_dir: "config/connections",
  ai: { key_env: "ANTHROPIC_API_KEY", key_set: false, model: "claude-opus-5-5",
        connections: [{ id: "shopify-allegro", name: "Shopify → Allegro", provider: "auto" }] },
};
const RULES: RulesSettings = {
  id: "shopify-allegro", managed: true, fields: ["brand", "price", "sku"],
  rules: { fail_on: "high", type_severity: {}, rules: [
    { name: "price-off", fields: ["price"], min_pct_diff: "5", severity: "critical" },
    { name: "brand-text", types: ["value_mismatch"], fields: ["brand"], severity: "low" }] },
  investigation: { provider: "auto", min_severity: "high" },
};

function mockApi(overrides: Record<string, (c: Call) => unknown> = {}) {
  calls = [];
  const routes: Record<string, (c: Call) => unknown> = {
    "GET /api/overview": () => makeOverview(),
    "GET /api/notifications": () => [],
    "GET /api/integrations": () => [CONNECTION],
    "GET /api/issues": (c) => (c.url.includes("status=resolved") ? [] : [ISSUE, PRICE_ISSUE, LOW]),
    "GET /api/issues/1": () => ISSUE,
    "POST /api/issues/1/investigate": () => ({ ...ISSUE, explanation_source: "playbook",
      explanation: { ...EXPLAINED.explanation!, likely_cause: "Stock job wrote 0." } }),
    "POST /api/issues/2/investigate": () => EXPLAINED,
    "GET /api/runs": () => [RUN, ERROR_RUN],
    "GET /api/runs/7": () => RUN,
    "GET /api/settings": () => SETTINGS,
    "PUT /api/settings/ai-key": (c) => ({ key_env: "ANTHROPIC_API_KEY", key_set: !!c.body.key }),
    "GET /api/connections/shopify-allegro/rules": () => RULES,
    "PUT /api/connections/shopify-allegro/rules": (c) => ({ ...RULES, ...c.body }),
    ...overrides,
  };
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    const call = { url, method, body: init?.body ? JSON.parse(String(init.body)) : null };
    calls.push(call);
    const handler = routes[`${method} ${url.split("?")[0]}`];
    if (!handler) return new Response(JSON.stringify({ detail: "not found" }), { status: 404 });
    return new Response(JSON.stringify(handler(call)), {
      status: 200, headers: { "Content-Type": "application/json" } });
  });
}

const sent = (method: string, path: string) =>
  calls.filter((c) => c.method === method && c.url.split("?")[0] === path);

function renderAt(path: string) {
  return render(<MemoryRouter initialEntries={[path]}><Layout /></MemoryRouter>);
}

beforeEach(() => {
  FakeEventSource.instances = [];
  mockApi();
});

describe("Integrity Checks page", () => {
  it("lists issues, filters by severity and status, and exports what is shown", async () => {
    renderAt("/checks");
    const table = await screen.findByRole("table");
    expect(within(table).getAllByRole("row")).toHaveLength(4);
    const severity = screen.getByRole("group", { name: "Severity" });
    fireEvent.click(within(severity).getByRole("button", { name: /Low/ }));
    expect(within(screen.getByRole("table")).getAllByRole("row")).toHaveLength(2);
    expect(screen.getByRole("link", { name: /Export CSV/ }))
      .toHaveAttribute("href", "/api/export/issues.csv?status=open&severity=low");

    fireEvent.click(screen.getByRole("button", { name: "Resolved" }));
    expect(await screen.findByText("Nothing found.")).toBeInTheDocument();
    expect(calls.some((c) => c.url.startsWith("/api/issues?status=resolved"))).toBe(true);
  });

  it("opens the issue drawer from a row", async () => {
    renderAt("/checks");
    fireEvent.click((await screen.findAllByText("SKU-1001"))[0]);
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });
});

describe("Test Runs page", () => {
  it("lists checks and shows one with its findings and downloads", async () => {
    renderAt("/runs");
    expect(await screen.findAllByText("1.2 s")).toHaveLength(2);
    expect(within(screen.getByRole("table")).getByText("Could not run")).toBeInTheDocument();
    fireEvent.click(within(screen.getByRole("table")).getByText("Issues found"));
    const drawer = await screen.findByRole("dialog", { name: "Check 7" });
    expect(await within(drawer).findByText("Findings (2)")).toBeInTheDocument();
    expect(within(drawer).getByText(/FAIL: 1 finding/)).toBeInTheDocument();
    expect(within(drawer).getByRole("link", { name: "CSV" }))
      .toHaveAttribute("href", "/api/runs/7/download?format=csv");
    fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });
});

describe("Reports page", () => {
  it("offers issue exports and per-check downloads (JUnit only for failed runs)", async () => {
    renderAt("/reports");
    expect(screen.getByRole("link", { name: /Open issues \(CSV\)/ }))
      .toHaveAttribute("href", "/api/export/issues.csv?status=open");
    const rows = within(await screen.findByRole("table")).getAllByRole("row");
    expect(within(rows[1]).getAllByRole("link").map((a) => a.textContent))
      .toEqual(["CSV", "JSON", "Text", "JUnit"]);
    expect(within(rows[2]).getAllByRole("link").map((a) => a.textContent)).toEqual(["JUnit"]);
  });
});

describe("AI Investigator page", () => {
  it("investigates every waiting serious issue and shows explanations", async () => {
    const bare = { explanation: null, explanation_source: null };
    mockApi({ "GET /api/issues": () => [{ ...ISSUE, ...bare }, { ...PRICE_ISSUE, ...bare }, LOW] });
    renderAt("/investigator");
    expect(await screen.findByText("Using the built-in playbook.")).toBeInTheDocument();
    fireEvent.click(await screen.findByRole("button", { name: "Investigate all 2" }));
    await waitFor(() => expect(sent("POST", "/api/issues/2/investigate")).toHaveLength(1));
    expect(sent("POST", "/api/issues/1/investigate")).toHaveLength(1);
    expect(await screen.findByText("Nothing waiting.")).toBeInTheDocument();
    expect(screen.getByText("Stock job wrote 0.")).toBeInTheDocument();
    expect(screen.getByText("Price feed rounding.")).toBeInTheDocument();
  });
});

describe("Settings page", () => {
  it("saves the Claude key without showing it again", async () => {
    renderAt("/settings");
    const input = await screen.findByLabelText("Claude API key");
    fireEvent.change(input, { target: { value: "sk-ant-test" } });
    fireEvent.click(screen.getByRole("button", { name: /Save key/ }));
    expect(await screen.findByText(/Key saved\. New investigations use Claude/)).toBeInTheDocument();
    expect(sent("PUT", "/api/settings/ai-key")[0].body).toEqual({ key: "sk-ant-test" });
    expect(input).toHaveValue("");
  });

  it("changes severities and the quality gate", async () => {
    renderAt("/settings");
    fireEvent.change(await screen.findByLabelText("Severity of brand-text"),
                     { target: { value: "accept" } });
    fireEvent.change(screen.getByLabelText(/counts as failed/), { target: { value: "critical" } });
    fireEvent.click(screen.getByRole("button", { name: /Save rules/ }));
    await waitFor(() => expect(sent("PUT", "/api/connections/shopify-allegro/rules")).toHaveLength(1));
    const body = sent("PUT", "/api/connections/shopify-allegro/rules")[0].body;
    expect(body.rules.fail_on).toBe("critical");
    expect(body.rules.rules[1]).toMatchObject({ name: "brand-text", suppress: true });
    expect(await screen.findByText(/re-checking now/)).toBeInTheDocument();
  });

  it("describes rules in plain words", () => {
    expect(describeRule(RULES.rules.rules[0])).toBe("price · differs by 5% or more");
    expect(describeRule({ name: "x", fields: ["stock"], became_zero: true }))
      .toBe("stock · dropped to 0");
    expect(describeRule({ name: "y" })).toBe("every finding");
  });
});
