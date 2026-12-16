import { CheckCircle2, Download, Loader2, Search, Sparkles } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, downloads, type IssueFilter } from "../api";
import { SeverityBadge } from "../components/Badges";
import { SEVERITY_ORDER, humanize, timeAgo } from "../format";
import { useDashboard } from "../state";
import type { Connection, Issue, Severity } from "../types";

/** Connections for filter dropdowns (reloaded when connections change). */
export function useConnections(): Connection[] {
  const { lastEvent } = useDashboard();
  const [items, setItems] = useState<Connection[]>([]);
  useEffect(() => { api.integrations().then(setItems).catch(() => setItems([])); }, [lastEvent]);
  return items;
}

const STATUSES = [["open", "Open"], ["resolved", "Resolved"], ["all", "All"]] as const;

export function IntegrityChecks() {
  const { lastEvent, openIssue } = useDashboard();
  const connections = useConnections();
  const [params, setParams] = useSearchParams();
  const filter: IssueFilter = {
    status: (params.get("status") as IssueFilter["status"]) || "open",
    severity: params.get("severity") ?? "",
    integration_id: params.get("connection") ?? "",
    q: params.get("q") ?? "",
  };
  const [text, setText] = useState(filter.q ?? "");
  const [issues, setIssues] = useState<Issue[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const set = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value); else next.delete(key);
    setParams(next, { replace: true });
  };

  useEffect(() => {
    const timer = setTimeout(() => { if (text !== (filter.q ?? "")) set("q", text.trim()); }, 300);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [text]);

  const key = `${filter.status}|${filter.integration_id}|${filter.q}`;
  useEffect(() => {
    let cancelled = false;
    api.issues({ status: filter.status, integration_id: filter.integration_id, q: filter.q })
      .then((list) => { if (!cancelled) { setIssues(list); setError(null); } })
      .catch((e: Error) => { if (!cancelled) setError(e.message); });
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, lastEvent]);

  const counts = useMemo(() => {
    const out = Object.fromEntries(SEVERITY_ORDER.map((s) => [s, 0])) as Record<Severity, number>;
    for (const i of issues ?? []) out[i.severity] += 1;
    return out;
  }, [issues]);
  const shown = (issues ?? []).filter((i) => !filter.severity || i.severity === filter.severity);

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Integrity Checks</h1>
          <p className="muted">Every difference found between your systems, from the first time it
            was seen until it is fixed.</p>
        </div>
        <a className="btn btn-ghost" href={downloads.issues(filter)} download>
          <Download size={16} aria-hidden /> Export CSV
        </a>
      </div>

      <section className="card">
        <div className="filters">
          <div className="segmented text-seg" role="group" aria-label="Status">
            {STATUSES.map(([value, label]) => (
              <button type="button" key={value} aria-pressed={filter.status === value}
                      onClick={() => set("status", value === "open" ? "" : value)}>{label}</button>
            ))}
          </div>
          <select className="select" aria-label="Connection" value={filter.integration_id}
                  onChange={(e) => set("connection", e.target.value)}>
            <option value="">All connections</option>
            {connections.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
          <label className="filter-search">
            <Search size={15} aria-hidden className="muted" />
            <input aria-label="Search issues" placeholder="SKU, field or text" value={text}
                   onChange={(e) => setText(e.target.value)} />
          </label>
        </div>
        <div className="sev-filter" role="group" aria-label="Severity">
          <button type="button" aria-pressed={!filter.severity} className="chip-btn"
                  onClick={() => set("severity", "")}>All {issues?.length ?? 0}</button>
          {SEVERITY_ORDER.filter((s) => counts[s] > 0 || filter.severity === s).map((s) => (
            <button type="button" key={s} aria-pressed={filter.severity === s}
                    className="chip-btn" onClick={() => set("severity", filter.severity === s ? "" : s)}>
              <SeverityBadge severity={s} /> {counts[s]}
            </button>
          ))}
        </div>

        {error && <div className="banner-error" role="alert">{error}</div>}
        {issues === null && !error && (
          <div className="loading"><Loader2 className="spin" aria-hidden /> Loading issues…</div>
        )}
        {issues !== null && shown.length === 0 && (
          <p className="muted empty-ok"><CheckCircle2 size={16} aria-hidden className="ok-icon" />{" "}
            {filter.status === "open" ? "No open issues here. Everything matches." : "Nothing found."}</p>
        )}
        {shown.length > 0 && (
          <div className="table-scroll">
            <table className="table">
              <thead>
                <tr><th>Product</th><th>Connection</th><th>Where</th><th>Problem</th>
                  <th>Severity</th><th>Status</th><th>First seen</th>
                  <th className="num">Checks</th><th><span className="sr-only">AI</span></th></tr>
              </thead>
              <tbody>
                {shown.map((i) => (
                  <tr key={i.id} className="clickable" onClick={() => openIssue(i.id)}>
                    <td className="issue-cell">
                      <span className="issue-sku">{i.sku ?? "–"}</span>
                      <span className="issue-detail">{i.detail}</span>
                    </td>
                    <td className="muted">{i.integration_name}</td>
                    <td><span className="chip">{i.location === "-" ? "product" : i.location}</span></td>
                    <td>{humanize(i.type)}</td>
                    <td><SeverityBadge severity={i.severity} /></td>
                    <td><span className={`pill status-${i.status}`}>
                      {i.status === "open" ? "Open" : `Resolved ${timeAgo(i.resolved_at)}`}</span></td>
                    <td className="nowrap muted">{timeAgo(i.first_seen)}</td>
                    <td className="num">{i.occurrences}</td>
                    <td>{i.explanation && (
                      <span title={`Explained by ${i.explanation_source === "claude" ? "Claude" : "playbook"}`}>
                        <Sparkles size={15} aria-label="Explained" className="accent" />
                      </span>)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
