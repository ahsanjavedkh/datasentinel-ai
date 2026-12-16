// Small typed client for the dashboard API. Same origin: `datasentinel serve` serves
// both this app and /api; in development Vite forwards /api to port 8000.
import type {
  ConnectionDetail, ConnectionDraft, Discovery, EndpointDraft, Mapping, Preset, Preview,
  TestResult,
} from "./setupTypes";
import type {
  AppSettings, Connection, Issue, Notification, Overview, RulesSettings, RunDetail, RunListItem,
  SearchResults,
} from "./types";

export interface IssueFilter {
  status?: "open" | "resolved" | "all";
  severity?: string;
  integration_id?: string;
  q?: string;
}

/** Query string from the filled-in values only. */
export function query(values: Record<string, string | number | undefined | null>): string {
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(values)) {
    if (v !== undefined && v !== null && v !== "") params.set(k, String(v));
  }
  const text = params.toString();
  return text ? `?${text}` : "";
}

/** Address of a download (a plain link: the browser saves the file). */
export const downloads = {
  run: (id: number, format: "json" | "csv" | "junit" | "text") =>
    `/api/runs/${id}/download${query({ format })}`,
  issues: (filter: IssueFilter = {}) => `/api/export/issues.csv${query({ ...filter })}`,
};

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

// Changes must carry this header: the server refuses them otherwise, so other
// websites open in the same browser cannot change anything here.
const CHANGE_HEADERS = { "X-DataSentinel": "1" };

async function request<T>(path: string, init?: RequestInit & { json?: unknown }): Promise<T> {
  const { json, ...rest } = init ?? {};
  const method = (rest.method ?? "GET").toUpperCase();
  const headers: Record<string, string> = { Accept: "application/json" };
  if (method !== "GET") Object.assign(headers, CHANGE_HEADERS);
  if (json !== undefined) headers["Content-Type"] = "application/json";
  let response: Response;
  try {
    response = await fetch(path, {
      ...rest, headers, body: json === undefined ? rest.body : JSON.stringify(json),
    });
  } catch {
    throw new ApiError(0, "Cannot reach DataSentinel. Is `datasentinel serve` running?");
  }
  if (!response.ok) {
    let message = `${response.status} ${response.statusText}`;
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") message = body.detail;
      else if (Array.isArray(body?.detail) && body.detail[0]?.msg) {
        const first = body.detail[0];
        message = `${(first.loc ?? []).slice(1).join(".")}: ${first.msg}`;
      }
    } catch {
      /* not JSON */
    }
    throw new ApiError(response.status, message);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export const api = {
  overview: (days: number) => request<Overview>(`/api/overview?days=${days}`),
  issue: (id: number) => request<Issue>(`/api/issues/${id}`),
  investigate: (id: number) =>
    request<Issue>(`/api/issues/${id}/investigate`, { method: "POST" }),
  runNow: (integrationId: string) =>
    request<{ started: boolean; reason?: string }>(
      `/api/integrations/${encodeURIComponent(integrationId)}/run`, { method: "POST" }),
  notifications: (hours = 24) => request<Notification[]>(`/api/notifications?hours=${hours}`),
  search: (q: string) => request<SearchResults>(`/api/search?q=${encodeURIComponent(q)}`),

  // step 4
  issues: (filter: IssueFilter = {}, limit = 1000) =>
    request<Issue[]>(`/api/issues${query({ ...filter, limit })}`),
  runs: (filter: { integration_id?: string; status?: string } = {}, limit = 200) =>
    request<RunListItem[]>(`/api/runs${query({ ...filter, limit })}`),
  run: (id: number) => request<RunDetail>(`/api/runs/${id}`),
  settings: () => request<AppSettings>("/api/settings"),
  saveAiKey: (key: string) =>
    request<{ key_env: string; key_set: boolean }>("/api/settings/ai-key",
                                                   { method: "PUT", json: { key } }),
  rules: (id: string) => request<RulesSettings>(`/api/connections/${encodeURIComponent(id)}/rules`),
  saveRules: (id: string, rules: RulesSettings["rules"],
              investigation: RulesSettings["investigation"]) =>
    request<RulesSettings>(`/api/connections/${encodeURIComponent(id)}/rules`,
                           { method: "PUT", json: { rules, investigation } }),

  // connections (step 3)
  integrations: () => request<Connection[]>("/api/integrations"),
  changeIntegration: (id: string, changes: { enabled?: boolean; interval_minutes?: number }) =>
    request<Connection>(`/api/integrations/${encodeURIComponent(id)}`,
                        { method: "PATCH", json: changes }),
  deleteIntegration: (id: string) =>
    request<void>(`/api/integrations/${encodeURIComponent(id)}`, { method: "DELETE" }),
  presets: () => request<Preset[]>("/api/setup/presets"),
  testEndpoint: (draft: EndpointDraft) =>
    request<TestResult>("/api/setup/test", { method: "POST", json: payloadEndpoint(draft) }),
  suggest: (source: Discovery | null, destination: Discovery | null,
            sourcePreset: string, destinationPreset: string) =>
    request<Mapping>("/api/setup/suggest", { method: "POST", json: {
      source, destination, source_preset: sourcePreset, destination_preset: destinationPreset,
    } }),
  preview: (source: EndpointDraft, destination: EndpointDraft, mapping: Mapping) =>
    request<Preview>("/api/setup/preview", { method: "POST", json: {
      source: payloadEndpoint(source), destination: payloadEndpoint(destination), mapping,
    } }),
  connection: (id: string) =>
    request<ConnectionDetail>(`/api/connections/${encodeURIComponent(id)}`),
  createConnection: (draft: ConnectionDraft) =>
    request<Connection>("/api/connections", { method: "POST", json: payloadConnection(draft) }),
  updateConnection: (id: string, draft: ConnectionDraft) =>
    request<Connection>(`/api/connections/${encodeURIComponent(id)}`,
                        { method: "PUT", json: payloadConnection(draft) }),
};

/** What the server accepts: no read-only flags, and empty secrets mean "keep saved". */
export function payloadEndpoint(draft: EndpointDraft): EndpointDraft {
  const { secret_saved: _saved, ...rest } = draft;
  const auth = { ...rest.auth };
  if (!auth.secret) auth.secret = null;
  if (!auth.username) auth.username = null;
  if (auth.type !== "api_key") auth.header_name = null;
  return { ...rest, items_path: rest.items_path?.trim() || null, auth };
}

function payloadConnection(draft: ConnectionDraft): ConnectionDraft {
  return { ...draft, source: payloadEndpoint(draft.source),
           destination: payloadEndpoint(draft.destination) };
}
