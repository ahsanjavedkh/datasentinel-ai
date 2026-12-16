// Step 3 pages against a fake API: Connections list, the Add-connection wizard and
// the Field Mapping page. Checks what is sent to the server, not just what is shown.
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Layout } from "./App";
import { canonicalName, mappingProblems, rawTypeFor } from "./components/MappingEditor";
import type { Mapping, Preset, Preview, TestResult } from "./setupTypes";
import { makeOverview } from "./test/fixtures";
import { FakeEventSource } from "./test/setup";

type Call = { url: string; method: string; body: any; headers: Record<string, string> };
let calls: Call[] = [];

const PRESETS: Preset[] = [
  { id: "demo_shop", label: "Demo shop", kind: "shop", description: "dummy shop",
    base_url: "http://127.0.0.1:8001", products_path: "/products", items_path: "items",
    auth: { type: "api_key", header_name: "X-API-Key", token_env: "SOURCE_API_KEY" },
    secret_hint: "Already in .env", pagination: { type: "page", page_size: 50 }, headers: {},
    notes: [] },
  { id: "demo_marketplace", label: "Demo marketplace", kind: "marketplace",
    description: "dummy marketplace", base_url: "http://127.0.0.1:8002",
    products_path: "/api/v1/items", items_path: "data", auth: { type: "bearer" },
    secret_hint: "", pagination: { type: "next_link", page_size: 50 }, headers: {}, notes: [] },
  { id: "custom", label: "Other REST API", kind: "any", description: "any JSON API",
    base_url: "https://", products_path: "/products", items_path: null, auth: { type: "none" },
    secret_hint: "", pagination: { type: "none" }, headers: {}, notes: [] },
];

const field = (path: string, types: string[], example: unknown) =>
  ({ path, types, example, count: 3 });

const SOURCE_OK: TestResult = { ok: true, items: 10, pages: 2, complete: false, elapsed_ms: 12,
  sample: [{ sku: "A" }], discovery: { records: 10, lists: [], fields: [
    field("sku", ["string"], "SKU-1"), field("price", ["number"], 9.5),
    field("stock", ["integer"], 3)] } };
const DEST_OK: TestResult = { ok: true, items: 8, pages: 2, complete: false, elapsed_ms: 15,
  sample: [{ code: "A" }], discovery: { records: 8, lists: [], fields: [
    field("product_code", ["string"], "SKU-1"), field("pricing.amount", ["string"], "9.50"),
    field("inventory.quantity", ["integer"], 3)] } };

const side = (path: string, raw_type: "string" | null = null) =>
  ({ path, raw_type, transforms: [] as unknown[] });
const MAPPING: Mapping = {
  match_key: { source: { ...side("sku"), transforms: ["strip", "upper"] },
               destination: { ...side("product_code"), transforms: ["strip", "upper"] } },
  fields: [{ name: "price", type: "decimal", source: side("price"),
             destination: side("pricing.amount", "string") }],
  variants: null,
};
const PREVIEW: Preview = {
  complete: true, matched: 2, findings: 1, by_type: { value_mismatch: 1 }, field_problems: {},
  unmappable_examples: [],
  source: { records: 2, products: 2, unmappable: 0, complete: true },
  destination: { records: 2, products: 2, unmappable: 0, complete: true },
  rows: [
    { sku: "SKU-1", variants: 0, variant_findings: 0,
      fields: { price: { source: "9.5", destination: "9.5", state: "same", detail: null } } },
    { sku: "SKU-2", variants: 0, variant_findings: 0,
      fields: { price: { source: "89.5", destination: "98.5", state: "different",
                         detail: "price differs" } } },
  ],
};
const CONNECTION = makeOverview().connections[0];
const DETAIL = {
  id: "shopify-allegro", name: "Shopify → Allegro", interval_minutes: 5,
  data_types: "Products", config_path: "config/connections/x.yaml", managed: true,
  source: { preset: "demo_shop", name: "source_shop", base_url: "http://127.0.0.1:8001",
            products_path: "/products", items_path: "items", headers: {}, secret_saved: true,
            auth: { type: "api_key", header_name: "X-API-Key", token_env: "SOURCE_API_KEY" },
            pagination: { type: "page", page_size: 5 } },
  destination: { preset: "demo_marketplace", name: "marketplace",
                 base_url: "http://127.0.0.1:8002", products_path: "/api/v1/items",
                 items_path: "data", headers: {}, secret_saved: true,
                 auth: { type: "bearer", token_env: "DESTINATION_API_TOKEN" },
                 pagination: { type: "next_link", page_size: 4 } },
  mapping: MAPPING,
};

function mockApi(overrides: Record<string, (c: Call) => unknown> = {}) {
  calls = [];
  const routes: Record<string, (c: Call) => unknown> = {
    "GET /api/overview": () => makeOverview(),
    "GET /api/notifications": () => [],
    "GET /api/integrations": () => [CONNECTION],
    "PATCH /api/integrations/shopify-allegro": (c) => ({ ...CONNECTION, ...c.body }),
    "DELETE /api/integrations/shopify-allegro": () => new Response(null, { status: 204 }),
    "GET /api/setup/presets": () => PRESETS,
    "POST /api/setup/test": (c) => (c.body.preset === "demo_shop" ? SOURCE_OK : DEST_OK),
    "POST /api/setup/suggest": () => MAPPING,
    "POST /api/setup/preview": () => PREVIEW,
    "POST /api/connections": () => CONNECTION,
    "GET /api/connections/shopify-allegro": () => DETAIL,
    "PUT /api/connections/shopify-allegro": () => CONNECTION,
    ...overrides,
  };
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    const call: Call = { url, method, body: init?.body ? JSON.parse(String(init.body)) : null,
                         headers: (init?.headers ?? {}) as Record<string, string> };
    calls.push(call);
    const handler = routes[`${method} ${url.split("?")[0]}`];
    if (!handler) return new Response(JSON.stringify({ detail: "not found" }), { status: 404 });
    const body = handler(call);
    if (body instanceof Response) return body;
    return new Response(JSON.stringify(body), {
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

describe("mapping helpers", () => {
  it("spot numbers sent as text and make safe names", () => {
    expect(rawTypeFor("decimal", field("p", ["string", "null"], "1"))).toBe("string");
    expect(rawTypeFor("decimal", field("p", ["number"], 1))).toBeNull();
    expect(rawTypeFor("string", field("p", ["string"], "x"))).toBeNull();
    expect(canonicalName("Stock Qty!")).toBe("stock_qty");
    expect(canonicalName("2nd price")).toBe("nd_price");
  });

  it("explain what is missing before saving", () => {
    expect(mappingProblems(MAPPING)).toEqual([]);
    const broken: Mapping = { ...MAPPING, match_key: { ...MAPPING.match_key, source: side("") },
      fields: [...MAPPING.fields, { name: "price", type: "string", source: side("x"),
                                    destination: side("") }] };
    expect(mappingProblems(broken)).toEqual([
      "Choose the product ID (SKU) field on both sides.",
      "Field: 'price' is used twice.",
      "Field 'price': choose a field on both sides.",
    ]);
  });
});

describe("Connections page", () => {
  it("lists connections and changes them with the dashboard header", async () => {
    renderAt("/connections");
    const card = (await screen.findByRole("heading", { name: "Shopify → Allegro" })).closest("li")!;
    expect(within(card).getByText("81.9%")).toBeInTheDocument();
    fireEvent.click(within(card).getByRole("button", { name: /Pause/ }));
    await waitFor(() => expect(sent("PATCH", "/api/integrations/shopify-allegro")).toHaveLength(1));
    const patch = sent("PATCH", "/api/integrations/shopify-allegro")[0];
    expect(patch.body).toEqual({ enabled: false });
    expect(patch.headers["X-DataSentinel"]).toBe("1");

    fireEvent.change(within(card).getByLabelText("Check Shopify → Allegro every"),
                     { target: { value: "15" } });
    await waitFor(() => expect(sent("PATCH", "/api/integrations/shopify-allegro")).toHaveLength(2));
    expect(sent("PATCH", "/api/integrations/shopify-allegro")[1].body).toEqual({ interval_minutes: 15 });
  });

  it("asks before removing a connection", async () => {
    renderAt("/connections");
    fireEvent.click(await screen.findByRole("button", { name: "Remove Shopify → Allegro" }));
    expect(sent("DELETE", "/api/integrations/shopify-allegro")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Yes, remove" }));
    await waitFor(() => expect(sent("DELETE", "/api/integrations/shopify-allegro")).toHaveLength(1));
  });
});

describe("Add connection", () => {
  it("tests both APIs, suggests fields, previews and saves", async () => {
    renderAt("/connections/new");
    const next = async () => fireEvent.click(await screen.findByRole("button", { name: /Next/ }));
    expect(await screen.findByRole("button", { name: /Demo shop/ })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: /Next/ })).toBeDisabled();

    fireEvent.change(screen.getByLabelText("Key or token"), { target: { value: "typed-key" } });
    fireEvent.click(screen.getByRole("button", { name: /Test connection/ }));
    expect(await screen.findByText(/Read 10 products from 2 page/)).toBeInTheDocument();
    expect(sent("POST", "/api/setup/test")[0].body.auth).toMatchObject({
      secret: "typed-key", token_env: "SOURCE_API_KEY" });
    await next();

    expect(await screen.findByRole("button", { name: /Demo marketplace/ })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(screen.getByRole("button", { name: /Test connection/ }));
    expect(await screen.findByText(/Read 8 products/)).toBeInTheDocument();
    await next();

    expect(await screen.findByLabelText("Field price Demo marketplace field")).toHaveValue("pricing.amount");
    expect(screen.getByText("sent as text")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Preview with real data/ }));
    expect(await screen.findByText(/products found on both sides/)).toBeInTheDocument();
    expect(screen.getByText("98.5").closest("td")).toHaveClass("cell-diff");
    await next();

    expect(screen.getByLabelText("Connection name")).toHaveValue("Demo shop → Demo marketplace");
    fireEvent.change(screen.getByLabelText("Check every"), { target: { value: "15" } });
    fireEvent.click(screen.getByRole("button", { name: /Save and start checking/ }));
    await waitFor(() => expect(sent("POST", "/api/connections")).toHaveLength(1));
    const body = sent("POST", "/api/connections")[0].body;
    expect(body).toMatchObject({ name: "Demo shop → Demo marketplace", interval_minutes: 15,
                                 mapping: MAPPING });
    expect(body.source.auth.secret).toBe("typed-key");
    expect(body.destination.auth.secret).toBeNull();     // empty: keep / use saved key
    expect(await screen.findByRole("heading", { name: "Connections" })).toBeInTheDocument();
  });

  it("explains a failed test and stays on the step", async () => {
    mockApi({ "POST /api/setup/test": () => ({ ok: false, message: "HTTP 401",
      hint: "The API refused the key." }) });
    renderAt("/connections/new");
    fireEvent.click(await screen.findByRole("button", { name: /Test connection/ }));
    expect(await screen.findByText("The API refused the key.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Next/ })).toBeDisabled();
  });

  it("shows a server refusal when saving", async () => {
    mockApi({ "PUT /api/connections/shopify-allegro": () => new Response(
      JSON.stringify({ detail: "enter the key or token for both APIs before saving" }),
      { status: 422 }) });
    renderAt("/connections/shopify-allegro");
    expect(await screen.findByRole("heading", { name: "Edit Shopify → Allegro" })).toBeInTheDocument();
    await screen.findByText(/Read 10 products/);
    fireEvent.click(screen.getByRole("button", { name: /Name and schedule/ }));
    fireEvent.click(await screen.findByRole("button", { name: /Save changes/ }));
    expect(await screen.findByText(/enter the key or token/)).toBeInTheDocument();
  });
});

describe("Field Mapping page", () => {
  it("loads a connection's fields, edits them and saves", async () => {
    renderAt("/mapping?c=shopify-allegro");
    const select = await screen.findByLabelText("Field price Demo shop field");
    await waitFor(() => expect(sent("POST", "/api/setup/test")).toHaveLength(2));
    expect(sent("POST", "/api/setup/test")[0].body.auth.secret).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Add field/ }));
    fireEvent.change(screen.getByLabelText("Field 2 Demo shop field"), { target: { value: "stock" } });
    fireEvent.change(screen.getByLabelText("Field stock type"), { target: { value: "integer" } });
    fireEvent.change(screen.getByLabelText("Field stock Demo marketplace field"),
                     { target: { value: "inventory.quantity" } });
    expect(select).toHaveValue("price");
    fireEvent.click(screen.getByRole("button", { name: /^Save$/ }));
    await waitFor(() => expect(sent("PUT", "/api/connections/shopify-allegro")).toHaveLength(1));
    const fields = sent("PUT", "/api/connections/shopify-allegro")[0].body.mapping.fields;
    expect(fields[1]).toEqual({ name: "stock", type: "integer", source: side("stock"),
                                destination: side("inventory.quantity") });
    expect(await screen.findByText(/A new check is running/)).toBeInTheDocument();
  });
});
