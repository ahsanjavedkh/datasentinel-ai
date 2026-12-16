import { Plus, Trash2 } from "lucide-react";
import type {
  CanonicalType, DiscoveredField, Discovery, FieldRow, KeyPair, Mapping, Preview, SidePath,
} from "../setupTypes";

const TYPES: { value: CanonicalType; label: string }[] = [
  { value: "string", label: "Text" },
  { value: "decimal", label: "Decimal number" },
  { value: "integer", label: "Whole number" },
  { value: "boolean", label: "Yes / no" },
  { value: "object", label: "Group of values" },
];

const empty = (): SidePath => ({ path: "", raw_type: null, transforms: [] });

/** Expected JSON type when the API sends numbers as text (e.g. "19.99"). */
export function rawTypeFor(type: CanonicalType, field: DiscoveredField | undefined) {
  if (!field || (type !== "decimal" && type !== "integer")) return null;
  const seen = field.types.filter((t) => t !== "null");
  return seen.length === 1 && seen[0] === "string" ? "string" as const : null;
}

export function canonicalName(text: string): string {
  return text.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^[^a-z]+/, "")
    .replace(/_+$/, "");
}

/** Plain-language reasons the mapping cannot be saved yet (empty = OK). */
export function mappingProblems(m: Mapping): string[] {
  const out: string[] = [];
  if (!m.match_key.source.path || !m.match_key.destination.path) {
    out.push("Choose the product ID (SKU) field on both sides.");
  }
  if (m.fields.length === 0) out.push("Add at least one field to compare.");
  const check = (rows: FieldRow[], where: string) => {
    const names = new Set<string>();
    rows.forEach((r, i) => {
      if (!/^[a-z][a-z0-9_]*$/.test(r.name)) out.push(`${where} row ${i + 1}: give it a name.`);
      else if (names.has(r.name)) out.push(`${where}: '${r.name}' is used twice.`);
      names.add(r.name);
      if (!r.source.path || !r.destination.path) {
        out.push(`${where} '${r.name || i + 1}': choose a field on both sides.`);
      }
    });
  };
  check(m.fields, "Field");
  if (m.variants) {
    if (!m.variants.match_key.source.path || !m.variants.match_key.destination.path) {
      out.push("Choose the variant ID field on both sides.");
    }
    check(m.variants.fields, "Variant field");
  }
  return out;
}

function PathSelect({ label, value, fields, onChange }: {
  label: string; value: string; fields: DiscoveredField[]; onChange: (path: string) => void;
}) {
  const known = fields.some((f) => f.path === value);
  return (
    <select className="input" aria-label={label} value={value}
            onChange={(e) => onChange(e.target.value)}>
      <option value="">Choose…</option>
      {value && !known && <option value={value}>{value} (not in sample)</option>}
      {fields.map((f) => (
        <option key={f.path} value={f.path}>
          {f.path}{f.example !== null && f.example !== undefined ? ` · ${String(f.example)}` : ""}
        </option>
      ))}
    </select>
  );
}

function Transforms({ side }: { side: SidePath }) {
  if (!side.transforms.length && side.raw_type !== "string") return null;
  return (
    <div className="chips">
      {side.raw_type === "string" && <span className="chip" title="The API sends this number as text">sent as text</span>}
      {side.transforms.map((t, i) => (
        <span className="chip" key={i} title="Clean-up applied before comparing">
          {typeof t === "string" ? t : "replace"}
        </span>
      ))}
    </div>
  );
}

function Rows({ rows, onChange, sourceFields, destinationFields, labels, preview, prefix }: {
  rows: FieldRow[];
  onChange: (rows: FieldRow[]) => void;
  sourceFields: DiscoveredField[];
  destinationFields: DiscoveredField[];
  labels: [string, string];
  preview?: Preview | null;
  prefix: string;
}) {
  const byPath = (list: DiscoveredField[], path: string) => list.find((f) => f.path === path);
  const update = (i: number, row: FieldRow) => onChange(rows.map((r, j) => (j === i ? row : r)));
  const setPath = (i: number, side: "source" | "destination", path: string) => {
    const row = rows[i];
    const field = byPath(side === "source" ? sourceFields : destinationFields, path);
    const name = row.name || canonicalName(path.split(".").pop() ?? "");
    update(i, { ...row, name, [side]: { ...row[side], path,
                                        raw_type: rawTypeFor(row.type, field) } });
  };
  const setType = (i: number, type: CanonicalType) => {
    const row = rows[i];
    update(i, {
      ...row, type,
      source: { ...row.source, raw_type: rawTypeFor(type, byPath(sourceFields, row.source.path)),
                transforms: type === "string" ? row.source.transforms : [] },
      destination: { ...row.destination,
                     raw_type: rawTypeFor(type, byPath(destinationFields, row.destination.path)),
                     transforms: type === "string" ? row.destination.transforms : [] },
    });
  };
  const problems = (name: string) => preview?.field_problems[name];

  return (
    <div className="table-scroll">
      <table className="table mapping-table">
        <thead>
          <tr><th>Compare as</th><th>Type</th><th>{labels[0]} field</th>
            <th>{labels[1]} field</th><th><span className="sr-only">Remove</span></th></tr>
        </thead>
        <tbody>
          {rows.map((row, i) => {
            const issue = problems(row.name);
            return (
              <tr key={i}>
                <td>
                  <input className="input" aria-label={`${prefix} ${i + 1} name`} value={row.name}
                         onChange={(e) => update(i, { ...row, name: canonicalName(e.target.value) })} />
                  {issue && (
                    <div className="error-text">
                      Could not read {[issue.source && `${issue.source} ${labels[0]}`,
                                        issue.destination && `${issue.destination} ${labels[1]}`]
                        .filter(Boolean).join(" and ")} value(s) as {TYPES.find((t) => t.value === row.type)?.label.toLowerCase()}.
                    </div>
                  )}
                </td>
                <td>
                  <select className="input" aria-label={`${prefix} ${row.name || i + 1} type`}
                          value={row.type} onChange={(e) => setType(i, e.target.value as CanonicalType)}>
                    {TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
                  </select>
                </td>
                <td>
                  <PathSelect label={`${prefix} ${row.name || i + 1} ${labels[0]} field`}
                              value={row.source.path} fields={sourceFields}
                              onChange={(p) => setPath(i, "source", p)} />
                  <Transforms side={row.source} />
                </td>
                <td>
                  <PathSelect label={`${prefix} ${row.name || i + 1} ${labels[1]} field`}
                              value={row.destination.path} fields={destinationFields}
                              onChange={(p) => setPath(i, "destination", p)} />
                  <Transforms side={row.destination} />
                </td>
                <td className="num">
                  <button type="button" className="icon-btn small-btn"
                          aria-label={`Remove ${row.name || "row"}`}
                          onClick={() => onChange(rows.filter((_, j) => j !== i))}>
                    <Trash2 size={15} aria-hidden />
                  </button>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <button type="button" className="btn btn-ghost btn-small"
              onClick={() => onChange([...rows, { name: "", type: "string", source: empty(),
                                                   destination: empty() }])}>
        <Plus size={15} aria-hidden /> Add field
      </button>
    </div>
  );
}

function KeyRow({ value, onChange, sourceFields, destinationFields, labels, what }: {
  value: KeyPair; onChange: (k: KeyPair) => void;
  sourceFields: DiscoveredField[]; destinationFields: DiscoveredField[];
  labels: [string, string]; what: string;
}) {
  return (
    <div className="key-row">
      <div className="field">
        <span className="field-label">{labels[0]}: {what}</span>
        <PathSelect label={`${labels[0]} ${what}`} value={value.source.path}
                    fields={sourceFields}
                    onChange={(path) => onChange({ ...value, source: { ...value.source, path } })} />
      </div>
      <div className="field">
        <span className="field-label">{labels[1]}: {what}</span>
        <PathSelect label={`${labels[1]} ${what}`} value={value.destination.path}
                    fields={destinationFields}
                    onChange={(path) => onChange({ ...value,
                                                   destination: { ...value.destination, path } })} />
      </div>
    </div>
  );
}

export function MappingEditor({ value, onChange, source, destination, labels, preview }: {
  value: Mapping;
  onChange: (m: Mapping) => void;
  source: Discovery | null;
  destination: Discovery | null;
  labels: [string, string];
  preview?: Preview | null;
}) {
  const sf = source?.fields ?? [];
  const df = destination?.fields ?? [];
  const sLists = source?.lists ?? [];
  const dLists = destination?.lists ?? [];
  const v = value.variants;
  const canVariants = Boolean(v) || (sLists.length > 0 && dLists.length > 0);
  const listFields = (lists: Discovery["lists"], path: string | undefined) =>
    lists.find((l) => l.path === path)?.fields ?? [];

  const toggleVariants = (on: boolean) => onChange({
    ...value,
    variants: on ? {
      source_path: sLists[0]?.path ?? "", destination_path: dLists[0]?.path ?? "",
      match_key: { source: { path: "", raw_type: null, transforms: ["strip", "upper"] },
                   destination: { path: "", raw_type: null, transforms: ["strip", "upper"] } },
      fields: [],
    } : null,
  });

  return (
    <div className="mapping">
      <h3 className="sub-title">Product ID</h3>
      <p className="muted small">The field that identifies the same product on both sides,
        usually the SKU. Spaces and upper/lower case are ignored.</p>
      <KeyRow value={value.match_key} labels={labels} what="product ID" sourceFields={sf}
              destinationFields={df}
              onChange={(match_key) => onChange({ ...value, match_key })} />

      <h3 className="sub-title">Fields to compare</h3>
      <Rows rows={value.fields} labels={labels} sourceFields={sf} destinationFields={df}
            preview={preview} prefix="Field"
            onChange={(fields) => onChange({ ...value, fields })} />

      {canVariants && (
        <>
          <label className="check">
            <input type="checkbox" checked={Boolean(v)}
                   onChange={(e) => toggleVariants(e.target.checked)} />
            Also compare variants (sizes, colours…)
          </label>
          {v && (
            <div className="variants">
              <div className="key-row">
                <div className="field">
                  <span className="field-label">{labels[0]}: variant list</span>
                  <select className="input" aria-label={`${labels[0]} variant list`}
                          value={v.source_path}
                          onChange={(e) => onChange({ ...value, variants: { ...v, source_path: e.target.value } })}>
                    {sLists.map((l) => <option key={l.path} value={l.path}>{l.path}</option>)}
                    {!sLists.some((l) => l.path === v.source_path) && <option value={v.source_path}>{v.source_path}</option>}
                  </select>
                </div>
                <div className="field">
                  <span className="field-label">{labels[1]}: variant list</span>
                  <select className="input" aria-label={`${labels[1]} variant list`}
                          value={v.destination_path}
                          onChange={(e) => onChange({ ...value, variants: { ...v, destination_path: e.target.value } })}>
                    {dLists.map((l) => <option key={l.path} value={l.path}>{l.path}</option>)}
                    {!dLists.some((l) => l.path === v.destination_path) && <option value={v.destination_path}>{v.destination_path}</option>}
                  </select>
                </div>
              </div>
              <KeyRow value={v.match_key} labels={labels} what="variant ID"
                      sourceFields={listFields(sLists, v.source_path)}
                      destinationFields={listFields(dLists, v.destination_path)}
                      onChange={(match_key) => onChange({ ...value, variants: { ...v, match_key } })} />
              <Rows rows={v.fields} labels={labels} prefix="Variant field"
                    sourceFields={listFields(sLists, v.source_path)}
                    destinationFields={listFields(dLists, v.destination_path)}
                    onChange={(fields) => onChange({ ...value, variants: { ...v, fields } })} />
            </div>
          )}
        </>
      )}
    </div>
  );
}

function show(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

export function PreviewTable({ preview, labels }: { preview: Preview; labels: [string, string] }) {
  const names = preview.rows[0] ? Object.keys(preview.rows[0].fields) : [];
  const types = Object.entries(preview.by_type)
    .map(([t, n]) => `${n} ${t.replace(/_/g, " ")}`).join(", ");
  return (
    <div className="preview">
      <p className="preview-summary" role="status">
        <strong>{preview.matched}</strong> products found on both sides
        {preview.complete ? "" : " in the sample"}.{" "}
        {preview.findings === 0 ? "No differences."
          : <><strong>{preview.findings}</strong> difference(s): {types}.</>}
        {(preview.source.unmappable > 0 || preview.destination.unmappable > 0) && (
          <span className="error-text">
            {" "}{preview.source.unmappable + preview.destination.unmappable} record(s) have no
            usable product ID{preview.unmappable_examples[0] ? `: ${preview.unmappable_examples[0]}` : ""}.
          </span>
        )}
      </p>
      {preview.rows.length > 0 && (
        <div className="table-scroll">
          <table className="table compact preview-table">
            <thead>
              <tr><th>SKU</th>{names.map((n) => <th key={n}>{n}</th>)}</tr>
            </thead>
            <tbody>
              {preview.rows.map((row) => (
                <tr key={row.sku}>
                  <td className="nowrap"><strong>{row.sku}</strong>
                    {row.variant_findings > 0 && <div className="small accent">{row.variant_findings} variant difference(s)</div>}
                  </td>
                  {names.map((n) => {
                    const cell = row.fields[n];
                    const diff = cell.state === "different";
                    return (
                      <td key={n} className={diff ? "cell-diff" : undefined} title={cell.detail ?? undefined}>
                        <div><span className="muted small">{labels[0]}:</span> {show(cell.source)}</div>
                        <div><span className="muted small">{labels[1]}:</span> {show(cell.destination)}</div>
                        {diff && <span className="sr-only">Different</span>}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
