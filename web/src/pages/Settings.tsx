import { CheckCircle2, KeyRound, Loader2, Save, ShieldAlert, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api";
import { humanize } from "../format";
import type { AppSettings, RuleItem, RulesSettings, Severity } from "../types";
import { useConnections } from "./IntegrityChecks";

const LEVELS: Severity[] = ["critical", "high", "medium", "low", "info"];

/** A rule's conditions in plain words, e.g. "price · differs by 5% or more". */
export function describeRule(rule: RuleItem): string {
  const parts: string[] = [];
  if (rule.fields?.length) parts.push(rule.fields.join(", "));
  if (rule.types?.length) parts.push(rule.types.map(humanize).join(", ").toLowerCase());
  if (rule.skus?.length) parts.push(`SKUs ${rule.skus.join(", ")}`);
  if (rule.level && rule.level !== "any") parts.push(`${rule.level}s only`);
  if (rule.became_zero) parts.push("dropped to 0");
  if (rule.min_pct_diff != null) parts.push(`differs by ${rule.min_pct_diff}% or more`);
  if (rule.max_pct_diff != null) parts.push(`differs by up to ${rule.max_pct_diff}%`);
  if (rule.min_abs_diff != null) parts.push(`difference ≥ ${rule.min_abs_diff}`);
  if (rule.max_abs_diff != null) parts.push(`difference ≤ ${rule.max_abs_diff}`);
  return parts.join(" · ") || "every finding";
}

function AiKeyCard({ settings, onSaved }: { settings: AppSettings; onSaved: () => void }) {
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const save = async (value: string) => {
    setBusy(true); setError(null); setMessage(null);
    try {
      const r = await api.saveAiKey(value);
      setKey("");
      setMessage(r.key_set ? "Key saved. New investigations use Claude." : "Key removed.");
      onSaved();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="card">
      <div className="card-head">
        <div>
          <h2><KeyRound size={18} aria-hidden className="accent" /> Claude (AI explanations)</h2>
          <p className="muted small">Optional. Without a key the built-in playbook explains issues
            offline. With a key, each explanation is a paid Claude API call
            ({settings.ai.model}).</p>
        </div>
        <span className={`pill ${settings.ai.key_set ? "health-healthy" : "health-paused"}`}>
          {settings.ai.key_set ? <><CheckCircle2 size={13} aria-hidden /> Key saved</> : "No key"}
        </span>
      </div>
      <form className="key-form" onSubmit={(e) => { e.preventDefault(); void save(key); }}>
        <label htmlFor="ai-key" className="sr-only">Claude API key</label>
        <input id="ai-key" className="input" type="password" autoComplete="off" value={key}
               placeholder={settings.ai.key_set ? "Saved. Paste a new key to replace it" : "sk-ant-…"}
               onChange={(e) => setKey(e.target.value)} />
        <button type="submit" className="btn btn-primary" disabled={busy || !key.trim()}>
          {busy ? <Loader2 size={16} className="spin" aria-hidden /> : <Save size={16} aria-hidden />} Save key
        </button>
        {settings.ai.key_set && (
          <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => save("")}>
            <Trash2 size={16} aria-hidden /> Remove
          </button>
        )}
      </form>
      <p className="muted small">Stored only in {settings.env_file} as {settings.ai.key_env}.
        Get a key at console.anthropic.com.</p>
      {message && <p className="saved" role="status"><CheckCircle2 size={15} aria-hidden /> {message}</p>}
      {error && <p className="error-text" role="alert">{error}</p>}
    </section>
  );
}

function RulesCard() {
  const connections = useConnections();
  const [selected, setSelected] = useState("");
  const [data, setData] = useState<RulesSettings | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const id = selected || connections[0]?.id || "";

  useEffect(() => {
    if (!id) return;
    setData(null); setError(null); setSaved(false);
    api.rules(id).then(setData).catch((e: Error) => setError(e.message));
  }, [id]);

  const change = (next: RulesSettings) => { setData(next); setSaved(false); };
  const setRule = (index: number, changes: Partial<RuleItem>) => data && change({
    ...data, rules: { ...data.rules,
                      rules: data.rules.rules.map((r, i) => (i === index ? { ...r, ...changes } : r)) } });

  const save = async () => {
    if (!data) return;
    setBusy(true); setError(null);
    try {
      setData(await api.saveRules(data.id, data.rules, data.investigation));
      setSaved(true);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="card">
      <div className="card-head">
        <div>
          <h2><ShieldAlert size={18} aria-hidden className="accent" /> Severity rules</h2>
          <p className="muted small">How serious each kind of difference is. Rules are checked top to
            bottom; the first that fits decides. Findings no rule fits keep a standard level.</p>
        </div>
        {connections.length > 0 && (
          <select className="select" aria-label="Rules for connection" value={id}
                  onChange={(e) => setSelected(e.target.value)}>
            {connections.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        )}
      </div>
      {connections.length === 0 && <p className="muted">Add a connection first.</p>}
      {error && <div className="banner-error" role="alert">{error}</div>}
      {id && !data && !error && <div className="loading"><Loader2 className="spin" aria-hidden /> Loading…</div>}
      {data && (
        <>
          <div className="form-grid">
            <div className="field">
              <label htmlFor="fail-on">A check counts as failed when a finding is at least</label>
              <select id="fail-on" className="input" value={data.rules.fail_on}
                      onChange={(e) => change({ ...data, rules: { ...data.rules, fail_on: e.target.value as Severity } })}>
                {LEVELS.map((l) => <option key={l} value={l}>{humanize(l)}</option>)}
              </select>
            </div>
            <div className="field">
              <label htmlFor="ai-provider">Explanations for this connection</label>
              <select id="ai-provider" className="input" value={data.investigation.provider}
                      onChange={(e) => change({ ...data, investigation: { ...data.investigation,
                        provider: e.target.value as RulesSettings["investigation"]["provider"] } })}>
                <option value="auto">Claude if a key is saved, else playbook</option>
                <option value="claude">Always Claude</option>
                <option value="playbook">Always the built-in playbook (nothing leaves this computer)</option>
              </select>
            </div>
          </div>
          <div className="table-scroll">
            <table className="table rules-table">
              <thead>
                <tr><th>Rule</th><th>Applies to</th><th>Severity</th><th><span className="sr-only">Remove</span></th></tr>
              </thead>
              <tbody>
                {data.rules.rules.map((r, i) => (
                  <tr key={r.name}>
                    <td><strong>{r.name}</strong>
                      {r.description && <div className="muted small">{r.description}</div>}</td>
                    <td className="small">{describeRule(r)}</td>
                    <td>
                      <select className="input input-small" aria-label={`Severity of ${r.name}`}
                              value={r.suppress ? "accept" : r.severity ?? "info"}
                              onChange={(e) => setRule(i, e.target.value === "accept"
                                ? { suppress: true, severity: r.severity ?? "info" }
                                : { suppress: false, severity: e.target.value as Severity })}>
                        {LEVELS.map((l) => <option key={l} value={l}>{humanize(l)}</option>)}
                        <option value="accept">Accept (known, ignore)</option>
                      </select>
                    </td>
                    <td className="num">
                      <button type="button" className="icon-btn small-btn" aria-label={`Remove rule ${r.name}`}
                              onClick={() => change({ ...data, rules: { ...data.rules,
                                rules: data.rules.rules.filter((_, j) => j !== i) } })}>
                        <Trash2 size={15} aria-hidden />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {data.rules.rules.length === 0 && <p className="muted small">No rules: every finding keeps its standard level.</p>}
          <div className="wizard-nav">
            <span className="muted small grow">
              {data.managed ? "Saved in this connection's settings file." :
                "This connection uses a hand-written YAML file; saving stores a copy in config/connections and leaves that file unchanged."}
              {" "}New rules and conditions can be added in the YAML file.
            </span>
            {saved && <span className="saved" role="status"><CheckCircle2 size={15} aria-hidden /> Saved; re-checking now.</span>}
            <button type="button" className="btn btn-primary" onClick={save} disabled={busy}>
              {busy ? <Loader2 size={16} className="spin" aria-hidden /> : <Save size={16} aria-hidden />} Save rules
            </button>
          </div>
        </>
      )}
    </section>
  );
}

export function Settings() {
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = () => api.settings().then(setSettings).catch((e: Error) => setError(e.message));
  useEffect(() => { void load(); }, []);

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Settings</h1>
          <p className="muted">How often each connection is checked is set on the Connections page.</p>
        </div>
      </div>
      {error && <div className="banner-error" role="alert">{error}</div>}
      {settings && <AiKeyCard settings={settings} onSaved={load} />}
      <RulesCard />
      {settings && (
        <section className="card">
          <h2>System</h2>
          <dl className="facts system-facts">
            <dt>Version</dt><dd>DataSentinel AI {settings.version}</dd>
            <dt>Automatic checks</dt><dd>{settings.scheduler_running ? "Running" : "Off (started with --no-monitor)"}</dd>
            <dt>History database</dt><dd><code>{settings.database}</code></dd>
            <dt>Private keys file</dt><dd><code>{settings.env_file}</code></dd>
            <dt>Connection files</dt><dd><code>{settings.connections_dir}</code></dd>
          </dl>
        </section>
      )}
    </div>
  );
}
