import { CheckCircle2, Loader2, PlugZap, XCircle } from "lucide-react";
import { useId, useState } from "react";
import type { EndpointDraft, Pagination, Preset, TestResult } from "../setupTypes";

/** A new endpoint draft filled from a preset. */
export function fromPreset(preset: Preset, name?: string): EndpointDraft {
  return {
    preset: preset.id,
    name: name ?? preset.label,
    base_url: preset.base_url,
    products_path: preset.products_path,
    items_path: preset.items_path,
    timeout_seconds: 10,
    verify_tls: true,
    headers: { ...preset.headers },
    auth: { type: preset.auth.type, header_name: preset.auth.header_name ?? null,
            token_env: preset.auth.token_env ?? null, secret: "", username: "" },
    pagination: { ...preset.pagination },
  };
}

function Field({ label, hint, children }: {
  label: string; hint?: string; children: (id: string) => React.ReactNode;
}) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {children(id)}
      {hint && <span className="field-hint">{hint}</span>}
    </div>
  );
}

function headersText(headers: Record<string, string>): string {
  return Object.entries(headers).map(([k, v]) => `${k}: ${v}`).join("\n");
}

function parseHeaders(text: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const line of text.split("\n")) {
    const at = line.indexOf(":");
    if (at > 0) out[line.slice(0, at).trim()] = line.slice(at + 1).trim();
  }
  return out;
}

export function EndpointForm({ side, value, onChange, presets, result, testing, onTest }: {
  side: "source" | "destination";
  value: EndpointDraft;
  onChange: (next: EndpointDraft) => void;
  presets: Preset[];
  result: TestResult | null;
  testing: boolean;
  onTest: () => void;
}) {
  const preset = presets.find((p) => p.id === value.preset);
  const [headers, setHeaders] = useState(headersText(value.headers));
  const set = (changes: Partial<EndpointDraft>) => onChange({ ...value, ...changes });
  const setAuth = (changes: Partial<EndpointDraft["auth"]>) =>
    set({ auth: { ...value.auth, ...changes } });
  const setPaging = (changes: Partial<Pagination>) =>
    set({ pagination: { ...value.pagination, ...changes } });
  const saved = value.secret_saved;
  const secretPlaceholder = saved ? "Saved. Leave empty to keep it" : preset?.secret_hint || "";
  const pg = value.pagination;

  const pickPreset = (id: string) => {
    const p = presets.find((x) => x.id === id);
    if (!p) return;
    const next = fromPreset(p);
    setHeaders(headersText(next.headers));
    onChange(next);
  };

  return (
    <div className="endpoint-form">
      <fieldset className="preset-grid">
        <legend>{side === "source" ? "Where the correct data lives (for example your shop)"
                                    : "Where it is copied to (for example a marketplace)"}</legend>
        {presets.map((p) => (
          <button type="button" key={p.id} aria-pressed={p.id === value.preset}
                  className="preset" onClick={() => pickPreset(p.id)}>
            <strong>{p.label}</strong>
            <span>{p.description}</span>
          </button>
        ))}
      </fieldset>
      {preset && preset.notes.length > 0 && (
        <ul className="preset-notes">{preset.notes.map((n) => <li key={n}>{n}</li>)}</ul>
      )}

      <div className="form-grid">
        <Field label="Name" hint="Shown in reports, e.g. 'My shop'.">
          {(id) => <input id={id} className="input" value={value.name}
                          onChange={(e) => set({ name: e.target.value })} />}
        </Field>
        <Field label="API address" hint="The start of the API's address.">
          {(id) => <input id={id} className="input" value={value.base_url} inputMode="url"
                          onChange={(e) => set({ base_url: e.target.value })} />}
        </Field>
        <Field label="Products path" hint="Added to the address to list products.">
          {(id) => <input id={id} className="input" value={value.products_path}
                          onChange={(e) => set({ products_path: e.target.value })} />}
        </Field>
        <Field label="Where the list is" hint="Name of the list in the answer; empty if the answer is the list.">
          {(id) => <input id={id} className="input" value={value.items_path ?? ""}
                          placeholder="(the whole answer)"
                          onChange={(e) => set({ items_path: e.target.value })} />}
        </Field>
        <Field label="Login">
          {(id) => (
            <select id={id} className="input" value={value.auth.type}
                    onChange={(e) => setAuth({ type: e.target.value as EndpointDraft["auth"]["type"] })}>
              <option value="none">No login</option>
              <option value="api_key">API key in a header</option>
              <option value="bearer">Access token (Bearer)</option>
              <option value="basic">User name and password</option>
            </select>
          )}
        </Field>
        {value.auth.type === "api_key" && (
          <Field label="Header name" hint="For example X-API-Key.">
            {(id) => <input id={id} className="input" value={value.auth.header_name ?? ""}
                            onChange={(e) => setAuth({ header_name: e.target.value })} />}
          </Field>
        )}
        {value.auth.type === "basic" && (
          <Field label="User name" hint={saved ? "Saved. Leave empty to keep it." : undefined}>
            {(id) => <input id={id} className="input" type="password" autoComplete="off"
                            value={value.auth.username ?? ""}
                            onChange={(e) => setAuth({ username: e.target.value })} />}
          </Field>
        )}
        {value.auth.type !== "none" && (
          <Field label={value.auth.type === "basic" ? "Password" : "Key or token"}
                 hint="Stored only in the private .env file on this computer.">
            {(id) => <input id={id} className="input" type="password" autoComplete="off"
                            value={value.auth.secret ?? ""} placeholder={secretPlaceholder}
                            onChange={(e) => setAuth({ secret: e.target.value })} />}
          </Field>
        )}
      </div>

      <details className="advanced">
        <summary>Advanced: paging, time-out, extra headers</summary>
        <div className="form-grid">
          <Field label="Paging">
            {(id) => (
              <select id={id} className="input" value={pg.type}
                      onChange={(e) => setPaging({ type: e.target.value as Pagination["type"] })}>
                <option value="none">One answer has everything</option>
                <option value="page">Page numbers (?page=1)</option>
                <option value="offset">Offset and limit (?offset=0)</option>
                <option value="next_link">"Next" link in the answer</option>
              </select>
            )}
          </Field>
          {pg.type !== "none" && (
            <Field label="Products per page">
              {(id) => <input id={id} className="input" type="number" min={1} max={1000}
                              value={pg.page_size ?? 50}
                              onChange={(e) => setPaging({ page_size: Number(e.target.value) })} />}
            </Field>
          )}
          {pg.type === "page" && (<>
            <Field label="Page parameter">
              {(id) => <input id={id} className="input" value={pg.page_param ?? "page"}
                              onChange={(e) => setPaging({ page_param: e.target.value })} />}
            </Field>
            <Field label="Page size parameter">
              {(id) => <input id={id} className="input" value={pg.page_size_param ?? "page_size"}
                              onChange={(e) => setPaging({ page_size_param: e.target.value })} />}
            </Field>
          </>)}
          {pg.type === "offset" && (<>
            <Field label="Offset parameter">
              {(id) => <input id={id} className="input" value={pg.offset_param ?? "offset"}
                              onChange={(e) => setPaging({ offset_param: e.target.value })} />}
            </Field>
            <Field label="Limit parameter">
              {(id) => <input id={id} className="input" value={pg.limit_param ?? "limit"}
                              onChange={(e) => setPaging({ limit_param: e.target.value })} />}
            </Field>
          </>)}
          {pg.type === "next_link" && (<>
            <Field label="Where the next link is">
              {(id) => <input id={id} className="input" value={pg.next_link_path ?? "links.next"}
                              onChange={(e) => setPaging({ next_link_path: e.target.value })} />}
            </Field>
            <Field label="Page size parameter">
              {(id) => <input id={id} className="input" value={pg.page_size_param ?? "limit"}
                              onChange={(e) => setPaging({ page_size_param: e.target.value })} />}
            </Field>
          </>)}
          <Field label="Time-out (seconds)">
            {(id) => <input id={id} className="input" type="number" min={1} max={300}
                            value={value.timeout_seconds ?? 10}
                            onChange={(e) => set({ timeout_seconds: Number(e.target.value) })} />}
          </Field>
          <Field label="Extra headers" hint="One per line, 'Name: value'. Not for keys.">
            {(id) => <textarea id={id} className="input" rows={2} value={headers}
                               onChange={(e) => { setHeaders(e.target.value);
                                                  set({ headers: parseHeaders(e.target.value) }); }} />}
          </Field>
        </div>
      </details>

      <div className="test-row">
        <button type="button" className="btn btn-ghost" onClick={onTest} disabled={testing}>
          {testing ? <Loader2 size={16} className="spin" aria-hidden /> : <PlugZap size={16} aria-hidden />}
          Test connection
        </button>
        <TestSummary result={result} />
      </div>
      {result?.ok && result.discovery && result.discovery.fields.length > 0 && (
        <details className="advanced">
          <summary>Fields found ({result.discovery.fields.length}) and a sample product</summary>
          <div className="table-scroll">
            <table className="table compact">
              <thead><tr><th>Field</th><th>Type</th><th>Example</th></tr></thead>
              <tbody>
                {result.discovery.fields.map((f) => (
                  <tr key={f.path}><td><code>{f.path}</code></td><td>{f.types.join(", ")}</td>
                    <td className="muted">{f.example === null ? "" : String(f.example)}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
          <pre className="raw">{JSON.stringify(result.sample?.[0] ?? null, null, 2)}</pre>
        </details>
      )}
    </div>
  );
}

export function TestSummary({ result }: { result: TestResult | null }) {
  if (!result) return <span className="muted small">Not tested yet.</span>;
  if (!result.ok) {
    return (
      <div className="test-result test-bad" role="alert">
        <XCircle size={16} aria-hidden />
        <div><strong>{result.hint}</strong><div className="small">{result.message}</div></div>
      </div>
    );
  }
  return (
    <div className="test-result test-ok" role="status">
      <CheckCircle2 size={16} aria-hidden />
      <div>
        <strong>Connected.</strong>{" "}
        {result.warning ?? `Read ${result.items} products from ${result.pages} page(s)` +
          `${result.complete ? "" : " (a sample; checks read every page)"} in ${result.elapsed_ms} ms.`}
      </div>
    </div>
  );
}
