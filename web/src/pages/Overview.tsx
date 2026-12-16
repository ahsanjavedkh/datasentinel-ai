import {
  ArrowRight, ChartArea, Copy, Ellipsis, Eye, LoaderCircle, Plug, RefreshCw, ShieldCheck,
  Sparkles, Table2, TriangleAlert, Activity,
} from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import {
  Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis,
  type TooltipContentProps,
} from "recharts";
import type { NameType, ValueType } from "recharts/types/component/DefaultTooltipContent";
import { api } from "../api";
import { Delta, HealthPill, PlatformTile, SeverityBadge } from "../components/Badges";
import { ExplanationView, InvestigateButton } from "../components/ExplanationView";
import { endpoints, periodLabel, signed, timeAgo, timeUntil } from "../format";
import { useDashboard } from "../state";
import type { ChartPoint, Connection, Issue, Overview as OverviewData } from "../types";

// Chart colors, validated for color-blind separation on the card surface (#0f1a2e).
export const PASSED_COLOR = "#0ea5a0";
export const FAILED_COLOR = "#e5484d";

const PERIODS = [
  { days: 1, label: "Last 24 Hours" },
  { days: 7, label: "Last 7 Days" },
  { days: 30, label: "Last 30 Days" },
];

// --- KPI cards ---------------------------------------------------------------

function KpiCard({ icon: Icon, label, value, children }: {
  icon: typeof Plug; label: string; value: string; children: React.ReactNode;
}) {
  return (
    <section className="card kpi" aria-label={label}>
      <div className="kpi-head">
        <span className="kpi-label">{label}</span>
        <span className="kpi-icon"><Icon size={18} aria-hidden /></span>
      </div>
      <div className="kpi-value">{value}</div>
      <div className="kpi-foot">{children}</div>
    </section>
  );
}

function Kpis({ data }: { data: OverviewData }) {
  const { active_connections: ac, checks_today: ct, integrity_score: is,
    issues_open: io } = data.kpis;
  const period = periodLabel(data.period_days);
  const dir = (n: number | null) => (n === null || n === 0 ? "flat" : n > 0 ? "up" : "down");
  return (
    <div className="kpi-grid">
      <KpiCard icon={Plug} label="Active Connections" value={String(ac.value)}>
        <Delta direction={ac.added_in_period ? "up" : "flat"} good="none"
               text={ac.added_in_period ? `+${ac.added_in_period} in ${period}`
                 : `${ac.total} configured`} />
      </KpiCard>
      <KpiCard icon={Activity} label="Checks Today" value={String(ct.value)}>
        <Delta direction={ct.yesterday === 0 ? "flat" : dir(ct.change_pct)} good="none"
               text={ct.yesterday === 0 ? "none yesterday"
                 : `${signed(ct.change_pct ?? 0, 0)}% vs yesterday`} />
      </KpiCard>
      <KpiCard icon={ShieldCheck} label="Integrity Score"
               value={is.value === null ? "–" : `${is.value}%`}>
        <Delta direction={dir(is.change_pp)} good="up"
               text={is.change_pp === null ? "no checks yet"
                 : `${signed(is.change_pp)} pp in ${period}`} />
      </KpiCard>
      <KpiCard icon={TriangleAlert} label="Issues Open" value={String(io.value)}>
        <Delta direction={io.at_period_start === 0 ? "flat" : dir(io.change_pct)} good="down"
               text={io.at_period_start === 0 ? `none open ${period.replace("last", "")} ago`
                 : `${signed(io.change_pct ?? 0, 0)}% in ${period}`} />
      </KpiCard>
    </div>
  );
}

// --- Checks over time ----------------------------------------------------------

function ChartTooltip({ active, payload, label }: TooltipContentProps<ValueType, NameType>) {
  if (!active || !payload?.length) return null;
  const point = payload[0].payload as ChartPoint;
  return (
    <div className="chart-tooltip">
      <div className="chart-tooltip-title">{label}</div>
      <div><span className="swatch" style={{ background: PASSED_COLOR }} />Passed
        <strong>{point.passed}</strong></div>
      <div><span className="swatch" style={{ background: FAILED_COLOR }} />Failed
        <strong>{point.failed}</strong></div>
    </div>
  );
}

function ChecksChart({ data }: { data: OverviewData }) {
  const [view, setView] = useState<"chart" | "table">("chart");
  const points = data.checks_over_time;
  const total = points.reduce((n, p) => n + p.passed + p.failed, 0);
  return (
    <section className="card chart-card">
      <div className="card-head">
        <div>
          <h2>Integrity checks over time</h2>
          <p className="muted small">{total} check{total === 1 ? "" : "s"} in the {periodLabel(data.period_days)}</p>
        </div>
        <div className="card-tools">
          <div className="legend" aria-hidden={view === "table"}>
            <span><span className="swatch" style={{ background: PASSED_COLOR }} />Passed</span>
            <span><span className="swatch" style={{ background: FAILED_COLOR }} />Failed</span>
          </div>
          <div className="segmented" role="group" aria-label="View">
            <button type="button" aria-pressed={view === "chart"} onClick={() => setView("chart")}
                    title="Chart"><ChartArea size={15} aria-hidden /></button>
            <button type="button" aria-pressed={view === "table"} onClick={() => setView("table")}
                    title="Table"><Table2 size={15} aria-hidden /></button>
          </div>
        </div>
      </div>
      {view === "chart" ? (
        <div className="chart-box">
          <ResponsiveContainer width="100%" height="100%" initialDimension={{ width: 600, height: 260 }}>
            <AreaChart data={points} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
              <defs>
                <linearGradient id="gPassed" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor={PASSED_COLOR} stopOpacity={0.35} />
                  <stop offset="100%" stopColor={PASSED_COLOR} stopOpacity={0} />
                </linearGradient>
                <linearGradient id="gFailed" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor={FAILED_COLOR} stopOpacity={0.3} />
                  <stop offset="100%" stopColor={FAILED_COLOR} stopOpacity={0} />
                </linearGradient>
              </defs>
              <CartesianGrid vertical={false} stroke="#1c2a44" />
              <XAxis dataKey="label" tickLine={false} axisLine={false} minTickGap={18}
                     tick={{ fill: "#7d8ba3", fontSize: 12 }} />
              <YAxis allowDecimals={false} tickLine={false} axisLine={false} width={40}
                     tick={{ fill: "#7d8ba3", fontSize: 12 }} />
              <Tooltip content={ChartTooltip} cursor={{ stroke: "#3b4c6b", strokeWidth: 1 }} />
              <Area type="monotone" dataKey="passed" name="Passed" stroke={PASSED_COLOR}
                    strokeWidth={2} fill="url(#gPassed)" dot={false}
                    activeDot={{ r: 4, stroke: "#0f1a2e", strokeWidth: 2 }} />
              <Area type="monotone" dataKey="failed" name="Failed" stroke={FAILED_COLOR}
                    strokeWidth={2} fill="url(#gFailed)" dot={false}
                    activeDot={{ r: 4, stroke: "#0f1a2e", strokeWidth: 2 }} />
            </AreaChart>
          </ResponsiveContainer>
        </div>
      ) : (
        <div className="table-scroll chart-box">
          <table className="table compact">
            <thead><tr><th>{data.period_days <= 1 ? "Hour" : "Day"}</th>
              <th className="num">Passed</th><th className="num">Failed</th></tr></thead>
            <tbody>
              {points.map((p) => (
                <tr key={p.start}><td>{p.label}</td><td className="num">{p.passed}</td>
                  <td className="num">{p.failed}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

// --- Connection health -----------------------------------------------------------

function ConnectionRow({ c }: { c: Connection }) {
  const { refresh } = useDashboard();
  const [starting, setStarting] = useState(false);
  const [source, destination] = endpoints(c.name, c.source_platform, c.destination_platform);
  const busy = starting || c.running;

  const runNow = async () => {
    setStarting(true);
    try {
      await api.runNow(c.id);
    } finally {
      setTimeout(() => { setStarting(false); refresh(); }, 600);
    }
  };

  return (
    <li className="conn">
      <div className="conn-tiles">
        <PlatformTile label={source} />
        <PlatformTile label={destination} />
      </div>
      <div className="conn-main">
        <div className="conn-name">{source} <ArrowRight size={13} aria-hidden /> {destination}</div>
        <div className="muted small">{c.data_types.join(" • ")}</div>
        <div className="muted small">
          {c.running ? "Checking now…" : `Checked ${timeAgo(c.last_run?.started_at)}`}
          {c.enabled && !c.running && c.next_check_at && ` · next ${timeUntil(c.next_check_at)}`}
          {c.integrity_score !== null && ` · score ${c.integrity_score}%`}
        </div>
      </div>
      <div className="conn-side">
        <HealthPill health={c.health} />
        <button type="button" className="icon-btn small-btn" onClick={runNow} disabled={busy}
                aria-label={`Check ${c.name} now`} title="Check now">
          <RefreshCw size={15} aria-hidden className={busy ? "spin" : ""} />
        </button>
      </div>
    </li>
  );
}

function ConnectionHealth({ data }: { data: OverviewData }) {
  return (
    <section className="card">
      <div className="card-head">
        <h2>Connection health</h2>
        <Link to="/connections" className="link">View All</Link>
      </div>
      {data.connections.length === 0
        ? <p className="muted">No connections yet. Add one on the Connections page.</p>
        : <ul className="conn-list">{data.connections.slice(0, 5).map((c) =>
            <ConnectionRow key={c.id} c={c} />)}</ul>}
    </section>
  );
}

// --- Recent issues -----------------------------------------------------------------

function RowMenu({ issue }: { issue: Issue }) {
  const { openIssue } = useDashboard();
  const [open, setOpen] = useState(false);
  return (
    <div className="row-menu" onClick={(e) => e.stopPropagation()}>
      <button type="button" className="icon-btn small-btn" aria-label={`Actions for ${issue.sku}`}
              aria-expanded={open} onClick={() => setOpen(!open)}
              onBlur={(e) => !e.currentTarget.parentElement?.contains(e.relatedTarget) && setOpen(false)}>
        <Ellipsis size={16} aria-hidden />
      </button>
      {open && (
        <div className="popover menu" role="menu">
          <button type="button" role="menuitem" onClick={() => { setOpen(false); openIssue(issue.id); }}>
            <Eye size={15} aria-hidden /> View details</button>
          <button type="button" role="menuitem"
                  onClick={() => { setOpen(false); openIssue(issue.id, true); }}>
            <Sparkles size={15} aria-hidden /> Investigate with AI</button>
          <button type="button" role="menuitem" onClick={() => {
            setOpen(false); void navigator.clipboard?.writeText(issue.sku ?? "");
          }}><Copy size={15} aria-hidden /> Copy SKU</button>
        </div>
      )}
    </div>
  );
}

function RecentIssues({ data }: { data: OverviewData }) {
  const { openIssue } = useDashboard();
  return (
    <section className="card issues-card">
      <div className="card-head">
        <h2>Recent integrity issues</h2>
        <Link to="/checks" className="link">View All</Link>
      </div>
      {data.recent_issues.length === 0 ? (
        <p className="muted empty-ok">No open issues. Everything matches.</p>
      ) : (
        <div className="table-scroll">
          <table className="table">
            <thead>
              <tr><th>Source</th><th>Destination</th><th>Field</th><th>Issue</th>
                <th>Severity</th><th>Detected</th><th><span className="sr-only">Actions</span></th></tr>
            </thead>
            <tbody>
              {data.recent_issues.map((issue) => {
                const [source, destination] = endpoints(issue.integration_name,
                  issue.source_platform, issue.destination_platform);
                return (
                  <tr key={issue.id} className="clickable" onClick={() => openIssue(issue.id)}>
                    <td>{source}</td>
                    <td>{destination}</td>
                    <td><span className="chip">{issue.field ?? (issue.location === "-" ? "product" : issue.location)}</span></td>
                    <td className="issue-cell">
                      <span className="issue-sku">{issue.sku ?? "–"}</span>
                      <span className="issue-detail">{issue.detail}</span>
                    </td>
                    <td><SeverityBadge severity={issue.severity} /></td>
                    <td className="nowrap muted">{timeAgo(issue.first_seen)}</td>
                    <td><RowMenu issue={issue} /></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

// --- AI Investigator panel -----------------------------------------------------

function AiPanel({ data }: { data: OverviewData }) {
  const { openIssue, refresh } = useDashboard();
  const [result, setResult] = useState<Issue | null>(null);
  const issue = result && result.id === data.ai_highlight?.id ? result : data.ai_highlight;
  return (
    <section className="card ai-card">
      <div className="card-head">
        <h2><Sparkles size={18} aria-hidden className="accent" /> AI Investigator</h2>
        <span className="ai-tag">AI-Powered</span>
      </div>
      {!issue ? (
        <p className="muted">No open issues to investigate.</p>
      ) : (
        <>
          <button type="button" className="ai-issue" onClick={() => openIssue(issue.id)}>
            <div className="ai-issue-top">
              <SeverityBadge severity={issue.severity} />
              <span className="muted small">{timeAgo(issue.first_seen)}</span>
            </div>
            <div className="ai-issue-title">{issue.sku} · {issue.field ?? issue.location}</div>
            <div className="muted small">{issue.detail}</div>
          </button>
          <ExplanationView issue={issue} />
          <InvestigateButton key={issue.id} issueId={issue.id}
                             onDone={(updated) => { setResult(updated); refresh(); }} />
        </>
      )}
    </section>
  );
}

// --- Page ---------------------------------------------------------------------------

export function Overview() {
  const { overview, error, days, setDays } = useDashboard();
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Integration Health</h1>
          <p className="muted">Monitor data integrity across connected systems</p>
        </div>
        <select className="select" value={days} aria-label="Period"
                onChange={(e) => setDays(Number(e.target.value))}>
          {PERIODS.map((p) => <option key={p.days} value={p.days}>{p.label}</option>)}
        </select>
      </div>

      {error && <div className="banner-error" role="alert">{error}</div>}
      {!overview ? (
        <div className="loading"><LoaderCircle className="spin" aria-hidden /> Loading live data…</div>
      ) : (
        <>
          <Kpis data={overview} />
          <div className="grid-2">
            <ChecksChart data={overview} />
            <ConnectionHealth data={overview} />
          </div>
          <div className="grid-2 grid-wide-left">
            <RecentIssues data={overview} />
            <AiPanel data={overview} />
          </div>
        </>
      )}
    </div>
  );
}
