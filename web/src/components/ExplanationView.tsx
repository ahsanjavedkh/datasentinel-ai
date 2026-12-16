// Shows how an issue was explained (Claude or the built-in playbook) and the
// "Investigate with AI" button. Used by the Overview panel and the issue drawer.
import { LoaderCircle, Sparkles } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { timeAgo } from "../format";
import type { Issue } from "../types";

export function ExplanationView({ issue }: { issue: Issue }) {
  const e = issue.explanation;
  if (!e) return <p className="muted">Not explained yet.</p>;
  const byClaude = issue.explanation_source === "claude";
  return (
    <div className="explanation">
      <div className="explanation-meta">
        <span className={`source-tag ${byClaude ? "source-claude" : ""}`}>
          {byClaude ? `Claude${e.model ? ` · ${e.model}` : ""}` : "Built-in playbook"}
        </span>
        <span className="muted">confidence: {e.confidence}</span>
        {e.investigated_at && <span className="muted">{timeAgo(e.investigated_at)}</span>}
      </div>
      <dl>
        <dt>Likely cause</dt>
        <dd>{e.likely_cause}</dd>
        <dt>Suggested fix</dt>
        <dd>{e.suggested_fix}</dd>
        {e.checks.length > 0 && (
          <>
            <dt>Check</dt>
            <dd>
              <ul>{e.checks.map((c) => <li key={c}>{c}</li>)}</ul>
            </dd>
          </>
        )}
      </dl>
      {e.note && <p className="note">{e.note}</p>}
    </div>
  );
}

/** Button that asks the server to investigate; reports the updated issue. */
export function InvestigateButton({ issueId, onDone, auto = false }: {
  issueId: number; onDone: (issue: Issue) => void; auto?: boolean;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const started = useRef(false);

  const run = async () => {
    setBusy(true);
    setError(null);
    try {
      onDone(await api.investigate(issueId));
    } catch (exc) {
      setError((exc as Error).message);
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    if (auto && !started.current) {
      started.current = true;
      void run();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [auto]);

  return (
    <div className="investigate">
      <button type="button" className="btn btn-primary btn-block" onClick={run}
              disabled={busy}>
        {busy ? <LoaderCircle size={16} className="spin" aria-hidden />
          : <Sparkles size={16} aria-hidden />}
        {busy ? "Investigating…" : "Investigate with AI"}
      </button>
      {error && <p className="error-text" role="alert">{error}</p>}
    </div>
  );
}
