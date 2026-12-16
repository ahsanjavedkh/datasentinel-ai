import {
  FileText, History, LayoutDashboard, Plug, Settings, ShieldCheck, Shuffle, Sparkles,
  type LucideIcon,
} from "lucide-react";
import { NavLink } from "react-router-dom";
import { useDashboard } from "../state";

export interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
}

export const NAV: NavItem[] = [
  { to: "/", label: "Overview", icon: LayoutDashboard },
  { to: "/connections", label: "Connections", icon: Plug },
  { to: "/mapping", label: "Field Mapping", icon: Shuffle },
  { to: "/checks", label: "Integrity Checks", icon: ShieldCheck },
  { to: "/investigator", label: "AI Investigator", icon: Sparkles },
  { to: "/runs", label: "Test Runs", icon: History },
  { to: "/reports", label: "Reports", icon: FileText },
  { to: "/settings", label: "Settings", icon: Settings },
];

export function Sidebar() {
  const { overview } = useDashboard();
  const score = overview?.kpis.integrity_score.value ?? null;
  const active = overview?.kpis.active_connections.value ?? 0;

  return (
    <aside className="sidebar">
      <div className="brand">
        <span className="brand-mark"><ShieldCheck size={20} aria-hidden /></span>
        <div>
          <div className="brand-name">DataSentinel <span>AI</span></div>
          <div className="brand-sub">Integration QA &amp; Data Integrity</div>
        </div>
      </div>

      <nav aria-label="Main">
        {NAV.map(({ to, label, icon: Icon }) => (
          <NavLink key={to} to={to} end={to === "/"}
                   className={({ isActive }) => `nav-item${isActive ? " active" : ""}`}>
            <Icon size={18} aria-hidden />
            {label}
          </NavLink>
        ))}
      </nav>

      <div className="health-card">
        <div className="health-card-title">Integration Health</div>
        <div className="health-card-value">{score === null ? "–" : `${score}%`}</div>
        <div className="meter" role="meter" aria-label="Integrity score"
             aria-valuemin={0} aria-valuemax={100} aria-valuenow={score ?? 0}>
          <span style={{ width: `${score ?? 0}%` }} />
        </div>
        <div className="health-card-sub">
          {active} active connection{active === 1 ? "" : "s"}
        </div>
      </div>
    </aside>
  );
}
