import { Bell, ChevronRight, CircleCheck, CircleX, OctagonAlert, Plug, Search } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { api } from "../api";
import { humanize, timeAgo } from "../format";
import { useDashboard } from "../state";
import type { Notification, SearchResults } from "../types";
import { SeverityBadge } from "./Badges";
import { NAV } from "./Sidebar";

/** Closes a popover when the user clicks elsewhere or presses Escape. */
function useDismiss(open: boolean, close: () => void) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const onClick = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) close();
    };
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && close();
    document.addEventListener("mousedown", onClick);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onClick);
      document.removeEventListener("keydown", onKey);
    };
  }, [open, close]);
  return ref;
}

function SearchBox() {
  const { openIssue } = useDashboard();
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<SearchResults | null>(null);
  const [open, setOpen] = useState(false);
  const ref = useDismiss(open, () => setOpen(false));

  useEffect(() => {
    const q = query.trim();
    if (!q) {
      setResults(null);
      return;
    }
    const timer = setTimeout(() => {
      api.search(q).then(setResults).catch(() => setResults(null));
    }, 250);
    return () => clearTimeout(timer);
  }, [query]);

  const empty = results && !results.integrations.length && !results.issues.length;
  return (
    <div className="search" ref={ref}>
      <Search size={16} aria-hidden className="search-icon" />
      <input type="search" value={query} placeholder="Search integrations, checks, or issues…"
             aria-label="Search" onFocus={() => setOpen(true)}
             onChange={(e) => { setQuery(e.target.value); setOpen(true); }} />
      {open && results && (
        <div className="popover search-results" role="listbox">
          {empty && <div className="popover-empty">Nothing found for “{query}”.</div>}
          {results.integrations.length > 0 && <div className="popover-label">Integrations</div>}
          {results.integrations.map((i) => (
            <button key={i.id} type="button" className="popover-row"
                    onClick={() => { setOpen(false); navigate("/connections"); }}>
              <Plug size={15} aria-hidden /> <span className="grow">{i.name}</span>
              <span className="muted">{i.data_types.join(" • ")}</span>
            </button>
          ))}
          {results.issues.length > 0 && <div className="popover-label">Issues</div>}
          {results.issues.slice(0, 8).map((issue) => (
            <button key={issue.id} type="button" className="popover-row"
                    onClick={() => { setOpen(false); openIssue(issue.id); }}>
              <SeverityBadge severity={issue.severity} />
              <span className="grow">
                <strong>{issue.sku ?? "–"}</strong> {humanize(issue.type)}
              </span>
              <span className="muted">{issue.status === "resolved" ? "resolved" : "open"}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

const NOTE_ICON = { "issue.new": OctagonAlert, "issue.resolved": CircleCheck,
  "check.error": CircleX } as const;

function Notifications() {
  const { overview, openIssue } = useDashboard();
  const [items, setItems] = useState<Notification[]>([]);
  const [open, setOpen] = useState(false);
  const [seen, setSeen] = useState(() => localStorage.getItem("ds.notifications.seen") ?? "");
  const ref = useDismiss(open, () => setOpen(false));

  useEffect(() => {
    api.notifications(24).then(setItems).catch(() => undefined);
  }, [overview?.generated_at]);

  const unread = items.filter((n) => n.at > seen).length;
  const toggle = () => {
    setOpen(!open);
    if (!open && items.length) {
      localStorage.setItem("ds.notifications.seen", items[0].at);
      setSeen(items[0].at);
    }
  };

  return (
    <div className="notifications" ref={ref}>
      <button type="button" className="icon-btn" onClick={toggle}
              aria-label={`Notifications${unread ? `, ${unread} new` : ""}`}>
        <Bell size={18} aria-hidden />
        {unread > 0 && <span className="dot" aria-hidden />}
      </button>
      {open && (
        <div className="popover notifications-list">
          <div className="popover-label">Last 24 hours</div>
          {items.length === 0 && <div className="popover-empty">No new alerts.</div>}
          {items.slice(0, 12).map((n) => {
            const Icon = NOTE_ICON[n.kind];
            return (
              <button key={n.id} type="button" className={`popover-row note-${n.kind.replace(".", "-")}`}
                      onClick={() => { setOpen(false); if (n.issue_id) openIssue(n.issue_id); }}>
                <Icon size={16} aria-hidden />
                <span className="grow">
                  <span className="note-title">{n.title}</span>
                  <span className="note-msg">{n.message}</span>
                </span>
                <span className="muted nowrap">{timeAgo(n.at)}</span>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}

export function Topbar() {
  const { live } = useDashboard();
  const { pathname } = useLocation();
  const page = NAV.find((n) => n.to !== "/" && (pathname === n.to
                                                || pathname.startsWith(`${n.to}/`)))?.label
    ?? "Overview";
  const liveText = { live: "Live", connecting: "Reconnecting…", offline: "Offline" }[live];

  return (
    <header className="topbar">
      <div className="breadcrumb">
        <span>Dashboard</span>
        <ChevronRight size={14} aria-hidden />
        <strong>{page}</strong>
      </div>
      <SearchBox />
      <div className="topbar-right">
        <span className={`live live-${live}`} title="Updates arrive automatically">
          <span className="live-dot" aria-hidden /> {liveText}
        </span>
        <Notifications />
        <span className="avatar" aria-label="QA user">QA</span>
      </div>
    </header>
  );
}
