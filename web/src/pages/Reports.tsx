import { Download, FileSpreadsheet, Loader2 } from "lucide-react";
import { useEffect, useState } from "react";
import { api, downloads } from "../api";
import { dateTime } from "../format";
import { useDashboard } from "../state";
import type { RunListItem } from "../types";
import { useConnections } from "./IntegrityChecks";
import { DownloadLinks, RunResult } from "./TestRuns";

const FORMATS = [
  ["CSV", "A spreadsheet of every finding; opens in Excel."],
  ["JSON", "The complete report, for other programs."],
  ["Text", "A short readable summary, grouped by product."],
  ["JUnit", "Test results for CI tools such as Jenkins or GitHub Actions."],
] as const;

export function Reports() {
  const { lastEvent } = useDashboard();
  const connections = useConnections();
  const [connection, setConnection] = useState("");
  const [runs, setRuns] = useState<RunListItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.runs({ integration_id: connection || undefined }, 30)
      .then((list) => { setRuns(list.filter((r) => r.status !== "running")); setError(null); })
      .catch((e: Error) => setError(e.message));
  }, [connection, lastEvent]);

  const scope = connection ? { integration_id: connection } : {};
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Reports</h1>
          <p className="muted">Download results to share, keep for audits or use in other tools.</p>
        </div>
        <select className="select" aria-label="Connection" value={connection}
                onChange={(e) => setConnection(e.target.value)}>
          <option value="">All connections</option>
          {connections.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select>
      </div>

      <section className="card">
        <div className="card-head">
          <div>
            <h2><FileSpreadsheet size={18} aria-hidden className="accent" /> Issue list</h2>
            <p className="muted small">All tracked issues with when they started and ended, as a
              spreadsheet.</p>
          </div>
        </div>
        <div className="report-buttons">
          <a className="btn btn-primary" download
             href={downloads.issues({ ...scope, status: "open" })}>
            <Download size={16} aria-hidden /> Open issues (CSV)
          </a>
          <a className="btn btn-ghost" download href={downloads.issues({ ...scope, status: "all" })}>
            <Download size={16} aria-hidden /> All issues, including fixed (CSV)
          </a>
        </div>
      </section>

      <section className="card">
        <div className="card-head">
          <div>
            <h2>Check reports</h2>
            <p className="muted small">The latest 30 checks. Each can be downloaded in four
              formats:</p>
          </div>
        </div>
        <dl className="format-list">
          {FORMATS.map(([name, what]) => <div key={name}><dt>{name}</dt><dd>{what}</dd></div>)}
        </dl>
        {error && <div className="banner-error" role="alert">{error}</div>}
        {runs === null && !error && <div className="loading"><Loader2 className="spin" aria-hidden /> Loading…</div>}
        {runs?.length === 0 && <p className="muted empty-ok">No finished checks yet.</p>}
        {runs && runs.length > 0 && (
          <div className="table-scroll">
            <table className="table compact">
              <thead>
                <tr><th>Check</th><th>Connection</th><th>Result</th><th className="num">Findings</th>
                  <th>Download</th></tr>
              </thead>
              <tbody>
                {runs.map((r) => (
                  <tr key={r.id}>
                    <td className="nowrap">#{r.id} · {dateTime(r.started_at)}</td>
                    <td>{r.integration_name}</td>
                    <td><RunResult status={r.status} /></td>
                    <td className="num">{r.discrepancies ?? "–"}</td>
                    <td><DownloadLinks run={r} /></td>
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
