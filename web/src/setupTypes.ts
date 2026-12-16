// Shapes used by the Connections and Field Mapping pages (match monitor/setup.py).

export type AuthType = "none" | "api_key" | "bearer" | "basic";
export type PaginationType = "none" | "page" | "offset" | "next_link";
export type CanonicalType = "string" | "integer" | "decimal" | "boolean" | "object";
export type RawType = "string" | "number" | "integer" | "boolean" | "object" | "any";

export interface Pagination {
  type: PaginationType;
  page_size?: number;
  page_param?: string;
  start_page?: number;
  page_size_param?: string;
  offset_param?: string;
  limit_param?: string;
  next_link_path?: string;
  max_pages?: number;
}

export interface AuthDraft {
  type: AuthType;
  header_name?: string | null;
  secret?: string | null;       // write-only: never comes back from the server
  username?: string | null;     // write-only
  token_env?: string | null;
  username_env?: string | null;
  password_env?: string | null;
}

export interface EndpointDraft {
  preset: string;
  name: string;
  base_url: string;
  products_path: string;
  items_path: string | null;
  timeout_seconds?: number;
  verify_tls?: boolean;
  headers: Record<string, string>;
  auth: AuthDraft;
  pagination: Pagination;
  secret_saved?: boolean;       // from the server: a key is stored in .env
}

export interface Preset {
  id: string;
  label: string;
  kind: "shop" | "marketplace" | "any";
  description: string;
  base_url: string;
  products_path: string;
  items_path: string | null;
  auth: { type: AuthType; header_name?: string; token_env?: string };
  secret_hint: string;
  pagination: Pagination;
  headers: Record<string, string>;
  notes: string[];
}

export interface SidePath {
  path: string;
  raw_type: RawType | null;
  transforms: unknown[];
}

export interface FieldRow {
  name: string;
  type: CanonicalType;
  source: SidePath;
  destination: SidePath;
}

export interface KeyPair {
  source: SidePath;
  destination: SidePath;
}

export interface VariantMapping {
  source_path: string;
  destination_path: string;
  match_key: KeyPair;
  fields: FieldRow[];
}

export interface Mapping {
  match_key: KeyPair;
  fields: FieldRow[];
  variants: VariantMapping | null;
}

export interface DiscoveredField {
  path: string;
  types: string[];
  example: unknown;
  count: number;
}

export interface Discovery {
  records: number;
  fields: DiscoveredField[];
  lists: { path: string; fields: DiscoveredField[] }[];
}

export interface TestResult {
  ok: boolean;
  message?: string;
  hint?: string;
  warning?: string;
  status_code?: number | null;
  items?: number;
  pages?: number;
  complete?: boolean;
  elapsed_ms?: number;
  sample?: Record<string, unknown>[];
  discovery?: Discovery;
}

export interface PreviewCell {
  source: unknown;
  destination: unknown;
  state: "same" | "different";
  detail: string | null;
}

export interface PreviewSide {
  records: number;
  products: number;
  unmappable: number;
  complete: boolean;
}

export interface Preview {
  complete: boolean;
  source: PreviewSide;
  destination: PreviewSide;
  matched: number;
  findings: number;
  by_type: Record<string, number>;
  field_problems: Record<string, { source?: number; destination?: number }>;
  unmappable_examples: string[];
  rows: { sku: string; fields: Record<string, PreviewCell>; variants: number;
          variant_findings: number }[];
}

export interface ConnectionDraft {
  name: string;
  interval_minutes: number;
  data_types: string;
  source: EndpointDraft;
  destination: EndpointDraft;
  mapping: Mapping;
}

export interface ConnectionDetail extends Omit<ConnectionDraft, "mapping"> {
  id: string;
  config_path: string;
  managed: boolean;
  mapping: Mapping | null;
}
