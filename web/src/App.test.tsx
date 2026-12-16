// The Overview page rendered against a fake API: numbers, live refresh, drawer,
// Investigate with AI, search, notifications and the planned pages.
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Layout } from "./App";
import { ISSUE, makeOverview, PRICE_ISSUE } from "./test/fixtures";
import { FakeEventSource } from "./test/setup";
import type { Issue, Notification } from "./types";

type Handler = (url: string, init?: RequestInit) => unknown;

let calls: Array<{ url: string; method: string }> = [];

function mockApi(overrides: Record<string, Handler> = {}) {
  calls = [];
  const routes: Record<string, Handler> = {
    "/api/overview": () => makeOverview(),
    "/api/notifications": (): Notification[] => [{
      id: "new-1", kind: "issue.new", severity: "critical", at: "2026-12-12T09:00:00+00:00",
      title: "New critical issue: SKU-1001", message: "stock differs", integration: "x",
      issue_id: 1,
    }],
    "/api/issues/1/investigate": (): Issue => ({
      ...ISSUE, explanation_source: "claude",
      explanation: { likely_cause: "A stock job wrote 0 for the white variant.",
        suggested_fix: "Re-send stock for SKU-1001-WHT.", checks: ["Job log"],
        confidence: "high", model: "claude-opus-5-5" },
    }),
    "/api/issues/1": () => ISSUE,
    "/api/issues/2": () => PRICE_ISSUE,
    "/api/search": () => ({ integrations: [], issues: [PRICE_ISSUE] }),
    "/api/integrations/shopify-allegro/run": () => ({ started: true }),
    ...overrides,
  };
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = String(input);
    calls.push({ url, method: init?.method ?? "GET" });
    const path = url.split("?")[0];
    const handler = routes[path];
    if (!handler) return new Response(JSON.stringify({ detail: "not found" }), { status: 404 });
    const body = handler(url, init);
    if (body instanceof Response) return body;
    return new Response(JSON.stringify(body), {
      status: 200, headers: { "Content-Type": "application/json" } });
  });
}

function renderAt(path = "/") {
  return render(<MemoryRouter initialEntries={[path]}><Layout /></MemoryRouter>);
}

beforeEach(() => {
  FakeEventSource.instances = [];
  mockApi();
});

describe("Overview page", () => {
  it("shows the KPI cards, connections, issues and AI panel", async () => {
    renderAt();
    expect(await screen.findByText("248")).toBeInTheDocument();
    expect(screen.getByText("+18% vs yesterday")).toBeInTheDocument();
    expect(screen.getAllByText("81.9%").length).toBe(2);        // KPI + sidebar card
    expect(screen.getByText("+0.8 pp in last 7 days")).toBeInTheDocument();
    expect(screen.getByText("-36% in last 7 days")).toBeInTheDocument();
    expect(screen.getByText("+2 in last 7 days")).toBeInTheDocument();
    expect(screen.getByText("3 active connections")).toBeInTheDocument();
    expect(screen.getByText("Products • Inventory")).toBeInTheDocument();
    expect(screen.getByText("Warning")).toBeInTheDocument();
    expect(screen.getByText("49 checks in the last 7 days")).toBeInTheDocument();
    const table = screen.getByRole("table");
    expect(within(table).getAllByText("source_shop")).toHaveLength(2);
    expect(within(table).getByText("SKU-1002")).toBeInTheDocument();
    expect(within(table).getByText("Critical")).toBeInTheDocument();
    expect(screen.getByText("The destination shows zero stock.")).toBeInTheDocument();
    expect(screen.getByText("Built-in playbook")).toBeInTheDocument();
  });

  it("refreshes by itself when a live event arrives", async () => {
    renderAt();
    await screen.findByText("248");
    mockApi({ "/api/overview": () => makeOverview({
      kpis: { ...makeOverview().kpis, checks_today: { value: 249, yesterday: 210, change_pct: 18.6 } },
    }) });
    act(() => FakeEventSource.instances[0].emit("hello"));
    expect(await screen.findByText("Live")).toBeInTheDocument();
    act(() => FakeEventSource.instances[0].emit("run.finished"));
    expect(await screen.findByText("249")).toBeInTheDocument();
    expect(calls.filter((c) => c.url.startsWith("/api/overview"))).toHaveLength(1);
  });

  it("investigates the highlighted issue with AI", async () => {
    renderAt();
    await screen.findByText("248");
    const panel = screen.getByRole("heading", { name: "AI Investigator" }).closest("section")!;
    fireEvent.click(within(panel).getByRole("button", { name: /Investigate with AI/ }));
    expect(await within(panel).findByText("A stock job wrote 0 for the white variant."))
      .toBeInTheDocument();
    expect(within(panel).getByText("Claude · claude-opus-5-5")).toBeInTheDocument();
    expect(calls).toContainEqual({ url: "/api/issues/1/investigate", method: "POST" });
  });

  it("opens the issue drawer with both values", async () => {
    renderAt();
    await screen.findByText("248");
    fireEvent.click(within(screen.getByRole("table")).getByText("SKU-1002"));
    const drawer = await screen.findByRole("dialog");
    expect(await within(drawer).findByText("89.5")).toBeInTheDocument();
    expect(within(drawer).getByText("99.5")).toBeInTheDocument();
    expect(within(drawer).getByText("2 checks")).toBeInTheDocument();
    fireEvent.click(within(drawer).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("row menu can start an investigation in the drawer", async () => {
    renderAt();
    await screen.findByText("248");
    fireEvent.click(screen.getByRole("button", { name: "Actions for SKU-1001" }));
    fireEvent.click(screen.getByRole("menuitem", { name: /Investigate with AI/ }));
    const drawer = await screen.findByRole("dialog");
    expect(await within(drawer).findByText("A stock job wrote 0 for the white variant."))
      .toBeInTheDocument();
  });

  it("changes the period", async () => {
    renderAt();
    await screen.findByText("248");
    fireEvent.change(screen.getByRole("combobox", { name: "Period" }), { target: { value: "30" } });
    await waitFor(() => expect(calls.some((c) => c.url === "/api/overview?days=30")).toBe(true));
    expect(localStorage.getItem("ds.period")).toBe("30");
  });

  it("starts a check on request", async () => {
    renderAt();
    await screen.findByText("248");
    fireEvent.click(screen.getByRole("button", { name: "Check Shopify → Allegro now" }));
    await waitFor(() => expect(calls).toContainEqual(
      { url: "/api/integrations/shopify-allegro/run", method: "POST" }));
  });

  it("explains when the server is not running", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("Failed to fetch"));
    renderAt();
    expect(await screen.findByRole("alert")).toHaveTextContent("datasentinel serve");
  });

  it("shows a friendly empty state", async () => {
    mockApi({ "/api/overview": () => makeOverview({ recent_issues: [], ai_highlight: null,
      connections: [] }) });
    renderAt();
    expect(await screen.findByText("No open issues. Everything matches.")).toBeInTheDocument();
    expect(screen.getByText("No open issues to investigate.")).toBeInTheDocument();
  });
});

describe("Top bar", () => {
  it("searches issues and opens one", async () => {
    renderAt();
    await screen.findByText("248");
    fireEvent.change(screen.getByRole("searchbox", { name: "Search" }), { target: { value: "1002" } });
    const results = await screen.findByRole("listbox");
    fireEvent.click(within(results).getByText("SKU-1002"));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    expect(calls.some((c) => c.url === "/api/search?q=1002")).toBe(true);
  });

  it("shows new notifications and marks them read", async () => {
    renderAt();
    const bell = await screen.findByRole("button", { name: "Notifications, 1 new" });
    fireEvent.click(bell);
    expect(screen.getByText("New critical issue: SKU-1001")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Notifications" })).toBeInTheDocument();
  });
});
