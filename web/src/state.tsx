// App-wide live state: the overview numbers, the chosen period, the live-update
// connection, and which issue (if any) is open in the side drawer.
import {
  createContext, useCallback, useContext, useEffect, useMemo, useRef, useState,
  type ReactNode,
} from "react";
import { api } from "./api";
import type { Overview } from "./types";

export type LiveStatus = "connecting" | "live" | "offline";

const LIVE_EVENTS = ["run.started", "run.finished", "issue.new", "issue.resolved",
  "issue.investigated", "integration.added", "integration.updated", "integration.removed"] as const;

interface DashboardState {
  overview: Overview | null;
  error: string | null;
  days: number;
  setDays: (days: number) => void;
  refresh: () => void;
  live: LiveStatus;
  lastEvent: number;            // bumps on every live event (for dependent views)
  openIssueId: number | null;
  openIssue: (id: number | null, investigate?: boolean) => void;
  investigateOnOpen: boolean;
}

const Ctx = createContext<DashboardState | null>(null);

export function useDashboard(): DashboardState {
  const value = useContext(Ctx);
  if (!value) throw new Error("useDashboard must be used inside <DashboardProvider>");
  return value;
}

/** Server-Sent Events from /api/events; calls `onChange` for every data change. */
function useLiveEvents(onChange: () => void): LiveStatus {
  const [status, setStatus] = useState<LiveStatus>("connecting");
  const callback = useRef(onChange);
  callback.current = onChange;

  useEffect(() => {
    if (typeof EventSource === "undefined") {
      setStatus("offline");
      return;
    }
    const source = new EventSource("/api/events");
    source.addEventListener("hello", () => setStatus("live"));
    source.onopen = () => setStatus("live");
    source.onerror = () => setStatus(source.readyState === EventSource.CLOSED
      ? "offline" : "connecting");                  // the browser reconnects by itself
    const handler = () => callback.current();
    for (const type of LIVE_EVENTS) source.addEventListener(type, handler);
    return () => source.close();
  }, []);
  return status;
}

export function DashboardProvider({ children }: { children: ReactNode }) {
  const [days, setDaysState] = useState<number>(
    () => Number(localStorage.getItem("ds.period")) || 7);
  const [overview, setOverview] = useState<Overview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [lastEvent, setLastEvent] = useState(0);
  const [openIssueId, setOpenIssueId] = useState<number | null>(null);
  const [investigateOnOpen, setInvestigateOnOpen] = useState(false);
  const pending = useRef<ReturnType<typeof setTimeout> | null>(null);
  const daysRef = useRef(days);
  daysRef.current = days;

  const load = useCallback(async () => {
    try {
      const data = await api.overview(daysRef.current);
      setOverview(data);
      setError(null);
    } catch (exc) {
      setError((exc as Error).message);
    }
  }, []);

  // Several events arrive together after a check: refresh once, shortly after.
  const refresh = useCallback(() => {
    if (pending.current) clearTimeout(pending.current);
    pending.current = setTimeout(() => {
      pending.current = null;
      void load();
    }, 250);
  }, [load]);

  const live = useLiveEvents(() => {
    setLastEvent((n) => n + 1);
    refresh();
  });

  useEffect(() => {
    void load();
  }, [load, days]);

  // Fallback refresh (also keeps "5 min ago" labels current).
  useEffect(() => {
    const timer = setInterval(() => void load(), live === "live" ? 60_000 : 15_000);
    return () => clearInterval(timer);
  }, [load, live]);

  const setDays = useCallback((value: number) => {
    localStorage.setItem("ds.period", String(value));
    setDaysState(value);
  }, []);

  const openIssue = useCallback((id: number | null, investigate = false) => {
    setInvestigateOnOpen(investigate);
    setOpenIssueId(id);
  }, []);

  const value = useMemo<DashboardState>(() => ({
    overview, error, days, setDays, refresh, live, lastEvent, openIssueId, openIssue,
    investigateOnOpen,
  }), [overview, error, days, setDays, refresh, live, lastEvent, openIssueId, openIssue,
    investigateOnOpen]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
