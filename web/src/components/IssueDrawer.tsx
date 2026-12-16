// Side panel with everything about one issue: values on both sides, its history,
// and the AI explanation (with "Investigate with AI").
import { ArrowRight, X } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api";
import { dateTime, endpoints, humanize, showValue, timeAgo } from "../format";
import { useDashboard } from "../state";
import type { Issue } from "../types";
import { SeverityBadge } from "./Badges";
import { ExplanationView, InvestigateButton } from "./ExplanationView";

export function IssueDrawer() {
  const { openIssueId, openIssue, investigateOnOpen, lastEvent, refresh } = useDashboard();
  const [issue, setIssue] = useState<Issue | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (openIssueId === null) {
      setIssue(null);
      return;
    }
    let current = true;
    api.issue(openIssueId)
      .then((data) => { if (current) { setIssue(data); setError(null); } })
      .catch((exc) => current && setError((exc as Error).message));
    return () => { current = false; };
  }, [openIssueId, lastEvent]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && openIssue(null);
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [openIssue]);

  if (openIssueId === null) return null;
  const [source, destination] = issue
    ? endpoints(issue.integration_name, issue.source_platform, issue.destination_platform)
    : ["Source", "Destination"];

  return (
    <div className="drawer-backdrop" onMouseDown={() => openIssue(null)}>
      <aside className="drawer" role="dialog" aria-modal="true" aria-label="Issue details"
             onMouseDown={(e) => e.stopPropagation()}>
        <header className="drawer-head">
          <div>
            <div className="muted small">Issue #{openIssueId}</div>
            <h2>{issue ? `${issue.sku ?? "–"} · ${humanize(issue.type)}` : "Loading…"}</h2>
          </div>
          <button type="button" className="icon-btn" aria-label="Close"
                  onClick={() => openIssue(null)}>
            <X size={18} aria-hidden />
          </button>
        </header>

        {error && <p className="error-text" role="alert">{error}</p>}
        {issue && (
          <div className="drawer-body">
            <div className="drawer-tags">
              <SeverityBadge severity={issue.severity} />
              <span className={`pill status-${issue.status}`}>
                {issue.status === "open" ? "Open" : "Resolved"}
              </span>
              <span className="chip">{issue.location === "-" ? "product" : issue.location}</span>
            </div>
            <p className="drawer-detail">{issue.detail}</p>

            <div className="compare">
              <div>
                <div className="compare-label">{source}</div>
                <code>{showValue(issue.source_value)}</code>
              </div>
              <ArrowRight size={18} aria-hidden className="muted" />
              <div>
                <div className="compare-label">{destination}</div>
                <code>{showValue(issue.destination_value)}</code>
              </div>
            </div>

            <dl className="facts">
              <dt>Integration</dt><dd>{issue.integration_name}</dd>
              <dt>First seen</dt><dd>{dateTime(issue.first_seen)} ({timeAgo(issue.first_seen)})</dd>
              <dt>Last seen</dt><dd>{dateTime(issue.last_seen)}</dd>
              <dt>Seen in</dt><dd>{issue.occurrences} check{issue.occurrences === 1 ? "" : "s"}</dd>
              {issue.resolved_at && <><dt>Resolved</dt><dd>{dateTime(issue.resolved_at)}</dd></>}
              {issue.rule && <><dt>Severity rule</dt><dd>{issue.rule}</dd></>}
            </dl>

            <h3 className="section-title">AI Investigator</h3>
            <ExplanationView issue={issue} />
            <InvestigateButton key={issue.id} issueId={issue.id} auto={investigateOnOpen}
                               onDone={(updated) => { setIssue(updated); refresh(); }} />
          </div>
        )}
      </aside>
    </div>
  );
}
