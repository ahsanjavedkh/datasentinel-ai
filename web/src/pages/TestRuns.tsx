import { AlertOctagon, CheckCircle2, Loader2, X, XCircle } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, downloads } from "../api";
import { SeverityBadge } from "../components/Badges";
import { SEVERITY_ORDER, dateTime, humanize } from "../format";
import { useDashboard } from "../state";
import type { RunDetail, RunListItem, RunStatus } from "../types";
import { useConnections } from "./IntegrityChecks";

const RESULT: Record<RunStatus, { label: string; icon: typeof CheckCircle2; cls: string }> = {
  passed: { label: "Passed", icon: CheckCircle2, cls: "health-healthy" },
  failed: { label: "Issues found", icon: AlertOctagon, cls: "health-warning" },
  error: { label: "Could not run", icon: XCircle, cls: "health-failing" },
  running: { label: "Running", icon: Loader2, cls: "health-pending" },
};

export function RunResult({ status }: { status: RunStatus }) {
  const r = RESULT[status];
  const Icon = r.icon;
  return (
    <span className={`pill ${r.cls}`}>
      <Icon size={13} aria-hidden className={status === "running" ? "spin" : ""} />{r.label}
    </span>
  );
}

export const triggerLabel = (t: string) => (t === "schedule" ? "Timer" : humanize(t));

export function duration(ms: number | null): string {
  if (ms === null || ms === undefined) return "–";
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

export function DownloadLinks({ run }: { run: { id: number; status: RunStatus } }) {
  const hasReport = run.status === "passed" || run.status === "failed";
  return (
    <span className="downloads">
      {hasReport && <>
        <a href={downloads.run(run.id, "csv")} download title="Spreadsheet (Excel)">CSV</a>
        <a href={downloads.run(run.id, "json")} download title="Full report for other tools">JSON</a>
        <a href={downloads.run(run.id, "text")} download title="Readable summary">Text</a>
      </>}
      <a href={downloads.run(run.id, "junit")} download title="For CI tools (Jenkins, GitHub)">JUnit</a>
    </span>
  );
}

function RunDrawer({ id, onClose }: { id: number; onClose: () => void }) {
  const [run, setRun] = useState<RunDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.run(id).then(setRun).catch((e: Error) => setError(e.message));
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [id, onClose]);

  const report = run?.report;
  const findings = report?.discrepancies ?? [];
  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <aside className="drawer" role="dialog" aria-modal="true" aria-label={`Check ${id}`}
             onClick={(e) => e.stopPropagation()}>
        <div className="drawer-head">
          <div>
            <div className="muted small">Check #{id}</div>
            <h2>{run?.integration_name ?? "…"}</h2>
          </div>
          <button type="button" className="icon-btn small-btn" aria-label="Close" onClick={onClose}>
            <X size={16} aria-hidden />
          </button>
        </div>
        <div className="drawer-body">
          {error && <div className="banner-error" role="alert">{error}</div>}
          {!run && !error && <div className="loading"><Loader2 className="spin" aria-hidden /> Loading…</div>}
          {run && (
            <>
              <div className="drawer-tags"><RunResult status={run.status} />
                <span className="muted small">{dateTime(run.started_at)} · {duration(run.duration_ms)} · started by {triggerLabel(run.trigger).toLowerCase()}</span>
              </div>
              {run.error && <p className="error-text">{run.error}</p>}
              {report && (
                <dl className="facts">
                  <dt>Products</dt>
                  <dd>{run.source_products} in source, {run.destination_products} in destination,
                    {" "}{run.matched} on both</dd>
                  <dt>Identical</dt><dd>{run.clean} product(s)</dd>
                  <dt>Score</dt><dd>{run.integrity_score}%</dd>
                  <dt>Quality gate</dt>
                  <dd>{report.quality_gate.verdict}: {report.quality_gate.blocking} finding(s) at or
                    above {report.quality_gate.fail_on}</dd>
                  <dt>Changes</dt><dd>{run.new_issues} new, {run.resolved_issues} resolved</dd>
                </dl>
              )}
              <div className="drawer-tags">
                {SEVERITY_ORDER.filter((s) => run.severity_counts[s] > 0).map((s) => (
                  <span key={s} className="nowrap"><SeverityBadge severity={s} /> {run.severity_counts[s]}</span>
                ))}
              </div>
              <div><span className="muted small">Download: </span><DownloadLinks run={run} /></div>
              {findings.length > 0 && (
                <>
                  <h3 className="section-title">Findings ({findings.length})</h3>
                  <ul className="finding-list">
                    {findings.map((f, i) => (
                      <li key={i}>
                        <SeverityBadge severity={f.severity} />
                        <div>
                          <strong>{f.sku ?? "(no SKU)"}</strong>{" "}
                          <span className="muted small">{humanize(f.type)}
                            {f.variant_sku || f.field ? ` · ${[f.variant_sku, f.field].filter(Boolean).join(".")}` : ""}
                            {f.suppressed ? " · accepted" : ""}</span>
                          <div className="small">{f.detail}</div>
                        </div>
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </>
          )}
        </div>
      </aside>
    </div>
  );
}

export function TestRuns() {
  const { lastEvent } = useDashboard();
  const connections = useConnections();
  const [params, setParams] = useSearchParams();
  const connection = params.get("connection") ?? "";
  const status = params.get("status") ?? "";
  const [runs, setRuns] = useState<RunListItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [openId, setOpenId] = useState<number | null>(null);
  const close = useCallback(() => setOpenId(null), []);

  const set = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value); else next.delete(key);
    setParams(next, { replace: true });
  };

  useEffect(() => {
    api.runs({ integration_id: connection || undefined, status: status || undefined })
      .then((list) => { setRuns(list); setError(null); })
      .catch((e: Error) => setError(e.message));
  }, [connection, status, lastEvent]);

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Test Runs</h1>
          <p className="muted">Every check, newest first. Click one for its findings and
            downloads.</p>
        </div>
      </div>
      <section className="card">
        <div className="filters">
          <select className="select" aria-label="Connection" value={connection}
                  onChange={(e) => set("connection", e.target.value)}>
            <option value="">All connections</option>
            {connections.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
          <select className="select" aria-label="Result" value={status}
                  onChange={(e) => set("status", e.target.value)}>
            <option value="">All results</option>
            <option value="passed">Passed</option>
            <option value="failed">Issues found</option>
            <option value="error">Could not run</option>
          </select>
        </div>
        {error && <div className="banner-error" role="alert">{error}</div>}
        {runs === null && !error && <div className="loading"><Loader2 className="spin" aria-hidden /> Loading checks…</div>}
        {runs?.length === 0 && <p className="muted empty-ok">No checks yet.</p>}
        {runs && runs.length > 0 && (
          <div className="table-scroll">
            <table className="table">
              <thead>
                <tr><th>Started</th><th>Connection</th><th>Result</th><th>Started by</th>
                  <th className="num">Duration</th><th className="num">Products</th>
                  <th className="num">Findings</th><th className="num">New / fixed</th>
                  <th className="num">Score</th></tr>
              </thead>
              <tbody>
                {runs.map((r) => (
                  <tr key={r.id} className="clickable" onClick={() => setOpenId(r.id)}>
                    <td className="nowrap">{dateTime(r.started_at)}</td>
                    <td>{r.integration_name}</td>
                    <td><RunResult status={r.status} /></td>
                    <td className="muted">{triggerLabel(r.trigger)}</td>
                    <td className="num">{duration(r.duration_ms)}</td>
                    <td className="num">{r.matched ?? "–"}</td>
                    <td className="num">{r.discrepancies ?? "–"}</td>
                    <td className="num">{r.status === "error" ? "–" : `${r.new_issues ?? 0} / ${r.resolved_issues ?? 0}`}</td>
                    <td className="num">{r.integrity_score === null ? "–" : `${r.integrity_score}%`}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      {openId !== null && <RunDrawer id={openId} onClose={close} />}
    </div>
  );
}
