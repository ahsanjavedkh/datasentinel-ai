import { ArrowRight, Loader2, Pause, Pencil, Play, Plus, RefreshCw, Shuffle, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { HealthPill, PlatformTile } from "../components/Badges";
import { platforms, timeAgo, timeUntil } from "../format";
import { useDashboard } from "../state";
import type { Connection } from "../types";

export const INTERVALS = [1, 5, 15, 30, 60, 240, 1440];

export function intervalLabel(minutes: number): string {
  if (minutes < 60) return `${minutes} min`;
  if (minutes < 1440) return `${minutes / 60} h`;
  return `${minutes / 1440} day`;
}

function ConnectionCard({ c, onChanged }: { c: Connection; onChanged: () => void }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [source, destination] = platforms(c.name, c.source_platform, c.destination_platform);

  const act = async (what: string, action: () => Promise<unknown>) => {
    setBusy(what);
    setError(null);
    try {
      await action();
      onChanged();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const intervals = INTERVALS.includes(c.interval_minutes)
    ? INTERVALS : [...INTERVALS, c.interval_minutes].sort((a, b) => a - b);

  return (
    <li className="card conn-card">
      <div className="conn-card-top">
        <div className="conn-tiles">
          <PlatformTile label={source} />
          <PlatformTile label={destination} />
        </div>
        <div className="conn-main">
          <h2 className="conn-name">{c.name}</h2>
          <div className="muted small">
            {source} <ArrowRight size={11} aria-hidden /> {destination} · {c.data_types.join(" • ")}
          </div>
        </div>
        <HealthPill health={c.health} />
      </div>

      <dl className="conn-stats">
        <div><dt>Integrity score</dt><dd>{c.integrity_score === null ? "—" : `${c.integrity_score}%`}</dd></div>
        <div><dt>Open issues</dt><dd>{c.open_issues}</dd></div>
        <div><dt>Last check</dt>
          <dd>{c.running ? "Checking now…" : timeAgo(c.last_run?.started_at)}
            {c.last_run?.status === "error" && <span className="error-text" title={c.last_run.error ?? ""}> (failed)</span>}
          </dd></div>
        <div><dt>Next check</dt>
          <dd>{!c.enabled ? "Paused" : c.next_check_at ? timeUntil(c.next_check_at) : "—"}</dd></div>
      </dl>
      {c.last_run?.status === "error" && c.last_run.error && (
        <p className="error-text conn-error">{c.last_run.error}</p>
      )}

      <div className="conn-actions">
        <label className="inline-field">
          <span className="muted small">Check every</span>
          <select className="input input-small" value={c.interval_minutes}
                  aria-label={`Check ${c.name} every`}
                  onChange={(e) => act("interval", () => api.changeIntegration(
                    c.id, { interval_minutes: Number(e.target.value) }))}>
            {intervals.map((m) => <option key={m} value={m}>{intervalLabel(m)}</option>)}
          </select>
        </label>
        <span className="grow" />
        <button type="button" className="btn btn-ghost btn-small" disabled={busy !== null || c.running}
                onClick={() => act("run", () => api.runNow(c.id))}>
          <RefreshCw size={15} aria-hidden className={busy === "run" || c.running ? "spin" : ""} />
          Check now
        </button>
        <button type="button" className="btn btn-ghost btn-small" disabled={busy !== null}
                onClick={() => act("pause", () => api.changeIntegration(c.id, { enabled: !c.enabled }))}>
          {c.enabled ? <Pause size={15} aria-hidden /> : <Play size={15} aria-hidden />}
          {c.enabled ? "Pause" : "Resume"}
        </button>
        <Link className="btn btn-ghost btn-small" to={`/mapping?c=${encodeURIComponent(c.id)}`}>
          <Shuffle size={15} aria-hidden /> Fields
        </Link>
        <Link className="btn btn-ghost btn-small" to={`/connections/${encodeURIComponent(c.id)}`}>
          <Pencil size={15} aria-hidden /> Edit
        </Link>
        {confirming ? (
          <span className="confirm" role="group" aria-label="Confirm removal">
            <span className="small">Remove it and its history?</span>
            <button type="button" className="btn btn-danger btn-small" disabled={busy !== null}
                    onClick={() => act("delete", () => api.deleteIntegration(c.id))}>
              Yes, remove
            </button>
            <button type="button" className="btn btn-ghost btn-small"
                    onClick={() => setConfirming(false)}>Cancel</button>
          </span>
        ) : (
          <button type="button" className="icon-btn small-btn" aria-label={`Remove ${c.name}`}
                  title="Remove" onClick={() => setConfirming(true)}>
            <Trash2 size={15} aria-hidden />
          </button>
        )}
      </div>
      {error && <p className="error-text" role="alert">{error}</p>}
    </li>
  );
}

export function Connections() {
  const { lastEvent, refresh } = useDashboard();
  const [items, setItems] = useState<Connection[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api.integrations().then((list) => { setItems(list); setError(null); })
      .catch((e: Error) => setError(e.message));
  }, []);

  useEffect(load, [load, lastEvent]);

  const changed = () => { load(); refresh(); };

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Connections</h1>
          <p className="muted">Each connection compares one source API with one destination API
            on its own timer.</p>
        </div>
        <Link to="/connections/new" className="btn btn-primary">
          <Plus size={16} aria-hidden /> Add connection
        </Link>
      </div>
      {error && <div className="banner-error" role="alert">{error}</div>}
      {items === null && !error && (
        <div className="loading"><Loader2 className="spin" aria-hidden /> Loading connections…</div>
      )}
      {items?.length === 0 && (
        <section className="card coming">
          <h2>No connections yet</h2>
          <p>Add your shop and a marketplace to start checking that their data matches.</p>
          <Link to="/connections/new" className="btn btn-primary">
            <Plus size={16} aria-hidden /> Add connection
          </Link>
        </section>
      )}
      {items && items.length > 0 && (
        <ul className="conn-cards">
          {items.map((c) => <ConnectionCard key={c.id} c={c} onChanged={changed} />)}
        </ul>
      )}
    </div>
  );
}
