import { KeyRound, Loader2, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { SeverityBadge } from "../components/Badges";
import { ExplanationView } from "../components/ExplanationView";
import { timeAgo } from "../format";
import { useDashboard } from "../state";
import type { AppSettings, Issue } from "../types";

const SERIOUS = new Set(["critical", "high"]);

export function AiInvestigator() {
  const { lastEvent, openIssue, refresh } = useDashboard();
  const [issues, setIssues] = useState<Issue[] | null>(null);
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<number | null>(null);
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null);

  useEffect(() => {
    api.issues({ status: "open" }).then(setIssues).catch((e: Error) => setError(e.message));
  }, [lastEvent]);
  useEffect(() => { api.settings().then(setSettings).catch(() => setSettings(null)); }, []);

  const waiting = (issues ?? []).filter((i) => SERIOUS.has(i.severity) && !i.explanation);
  const explained = (issues ?? []).filter((i) => i.explanation)
    .sort((a, b) => (b.explanation?.investigated_at ?? "")
      .localeCompare(a.explanation?.investigated_at ?? ""));

  const replace = (updated: Issue) =>
    setIssues((list) => list?.map((i) => (i.id === updated.id ? updated : i)) ?? null);

  const investigate = async (id: number) => {
    setBusy(id);
    setError(null);
    try {
      replace(await api.investigate(id));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const investigateAll = async () => {
    const todo = [...waiting];
    setProgress({ done: 0, total: todo.length });
    for (const [n, issue] of todo.entries()) {
      await investigate(issue.id);
      setProgress({ done: n + 1, total: todo.length });
    }
    setProgress(null);
    refresh();
  };

  const usingClaude = settings?.ai.key_set;
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>AI Investigator</h1>
          <p className="muted">Explains the likely cause of a problem and how to fix it. Finding
            problems and their severity never depends on AI.</p>
        </div>
      </div>

      <section className="card ai-status">
        <Sparkles size={22} aria-hidden className="accent" />
        <div className="grow">
          {settings === null ? <span className="muted">Checking AI settings…</span>
            : usingClaude ? (
              <><strong>Using Claude ({settings.ai.model}).</strong>
                <div className="muted small">Product data of the issue (SKU and values) is sent to
                  Anthropic; addresses and keys never are.</div></>
            ) : (
              <><strong>Using the built-in playbook.</strong>
                <div className="muted small">It explains common causes offline. Add a Claude API key
                  in Settings for explanations written for each case.</div></>
            )}
        </div>
        <Link to="/settings" className="btn btn-ghost btn-small"><KeyRound size={15} aria-hidden /> AI settings</Link>
      </section>

      {error && <div className="banner-error" role="alert">{error}</div>}
      {issues === null && !error && <div className="loading"><Loader2 className="spin" aria-hidden /> Loading…</div>}

      {issues && (
        <section className="card">
          <div className="card-head">
            <div>
              <h2>Waiting for an explanation</h2>
              <p className="muted small">Open critical and high issues not explained yet.</p>
            </div>
            {waiting.length > 0 && (
              <button type="button" className="btn btn-primary btn-small" onClick={investigateAll}
                      disabled={busy !== null || progress !== null}>
                {progress ? <Loader2 size={15} className="spin" aria-hidden /> : <Sparkles size={15} aria-hidden />}
                {progress ? `Investigating ${progress.done + 1} of ${progress.total}…`
                  : `Investigate all ${waiting.length}`}
              </button>
            )}
          </div>
          {waiting.length === 0 ? <p className="muted empty-ok">Nothing waiting.</p> : (
            <ul className="wait-list">
              {waiting.map((i) => (
                <li key={i.id}>
                  <SeverityBadge severity={i.severity} />
                  <button type="button" className="link-btn grow" onClick={() => openIssue(i.id)}>
                    <strong>{i.sku ?? "–"}</strong> <span className="muted">{i.detail}</span>
                  </button>
                  <span className="muted small nowrap">{i.integration_name}</span>
                  <button type="button" className="btn btn-ghost btn-small"
                          disabled={busy !== null || progress !== null}
                          onClick={() => investigate(i.id)}
                          aria-label={`Investigate ${i.sku ?? i.id}`}>
                    {busy === i.id ? <Loader2 size={15} className="spin" aria-hidden /> : <Sparkles size={15} aria-hidden />}
                    Investigate
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {explained.length > 0 && (
        <section className="explained-grid" aria-label="Explained issues">
          {explained.map((i) => (
            <article key={i.id} className="card explained">
              <div className="explained-head">
                <SeverityBadge severity={i.severity} />
                <button type="button" className="link-btn" onClick={() => openIssue(i.id)}>
                  <strong>{i.sku ?? "–"}</strong>
                </button>
                <span className="muted small grow">{i.integration_name}</span>
                <span className="muted small">{timeAgo(i.explanation?.investigated_at)}</span>
              </div>
              <p className="muted small explained-detail">{i.detail}</p>
              <ExplanationView issue={i} />
            </article>
          ))}
        </section>
      )}
    </div>
  );
}
