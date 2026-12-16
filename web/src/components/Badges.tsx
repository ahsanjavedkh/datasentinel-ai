// Status indicators. Each pairs color with an icon and a word, never color alone.
import {
  CircleAlert, CircleCheck, CirclePause, CircleX, Clock, Info, Minus, OctagonAlert,
  TrendingDown, TrendingUp, TriangleAlert, type LucideIcon,
} from "lucide-react";
import { initials } from "../format";
import type { Health, Severity } from "../types";

const SEVERITY_ICON: Record<Severity, LucideIcon> = {
  critical: OctagonAlert, high: TriangleAlert, medium: CircleAlert, low: Info, info: Info,
};

export function SeverityBadge({ severity }: { severity: Severity }) {
  const Icon = SEVERITY_ICON[severity];
  return (
    <span className={`badge sev-${severity}`}>
      <Icon size={13} aria-hidden />
      {severity.charAt(0).toUpperCase() + severity.slice(1)}
    </span>
  );
}

const HEALTH: Record<Health, { icon: LucideIcon; label: string }> = {
  healthy: { icon: CircleCheck, label: "Healthy" },
  warning: { icon: TriangleAlert, label: "Warning" },
  failing: { icon: CircleX, label: "Failing" },
  paused: { icon: CirclePause, label: "Paused" },
  pending: { icon: Clock, label: "Pending" },
};

export function HealthPill({ health }: { health: Health }) {
  const { icon: Icon, label } = HEALTH[health];
  return (
    <span className={`pill health-${health}`}>
      <Icon size={13} aria-hidden />
      {label}
    </span>
  );
}

/** A change vs. an earlier value; `good` says which direction is good news. */
export function Delta({ text, direction, good }: {
  text: string; direction: "up" | "down" | "flat"; good: "up" | "down" | "none";
}) {
  const Icon = direction === "up" ? TrendingUp : direction === "down" ? TrendingDown : Minus;
  const tone = good === "none" || direction === "flat" ? "neutral"
    : direction === good ? "good" : "bad";
  return (
    <span className={`delta delta-${tone}`}>
      <Icon size={14} aria-hidden />
      {text}
    </span>
  );
}

export function PlatformTile({ label }: { label: string }) {
  let hash = 0;
  for (const c of label) hash = (hash * 31 + c.charCodeAt(0)) % 360;
  return (
    <span className="platform-tile" title={label}
          style={{ background: `hsl(${hash} 45% 24%)`, color: `hsl(${hash} 80% 82%)` }}>
      {initials(label)}
    </span>
  );
}
