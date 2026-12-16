"""The numbers behind the dashboard's Overview page, all computed from stored results."""

from __future__ import annotations

from datetime import datetime, timedelta, tzinfo
from typing import Any

from datasentinel.monitor.service import MonitorService
from datasentinel.monitor.store import Integration, iso, parse_time

HEALTH = {None: "pending", "error": "failing", "failed": "warning", "passed": "healthy"}


def _pct_change(now: float, before: float) -> float | None:
    if before == 0:
        return None if now == 0 else 100.0
    return round(100.0 * (now - before) / before, 1)


def connection_summary(service: MonitorService, integration: Integration) -> dict[str, Any]:
    store = service.store
    last = store.last_run(integration.id)
    last_ok = next((r for r in store.list_runs(integration_id=integration.id, limit=50)
                    if r["status"] in ("passed", "failed")), None)
    counts = {s: 0 for s in ("critical", "high", "medium", "low", "info")}
    for row in store.query("SELECT severity, COUNT(*) AS n FROM issues WHERE integration_id=? "
                           "AND status='open' GROUP BY severity", (integration.id,)):
        counts[row["severity"]] = row["n"]
    return {
        **integration.to_dict(),
        "health": HEALTH[last["status"] if last else None] if integration.enabled else "paused",
        "running": service.is_running(integration.id),
        "last_run": last,
        "integrity_score": last_ok["integrity_score"] if last_ok else None,
        "open_issues": sum(counts.values()),
        "open_by_severity": counts,
        "next_check_at": service.next_check_at(integration),
    }


def overview(service: MonitorService, *, days: int = 7, now: datetime | None = None,
             tz: tzinfo | None = None) -> dict[str, Any]:
    store = service.store
    now = (now or service._clock()).astimezone(tz)  # local time for "today" and day labels
    start = now - timedelta(days=days)
    integrations = store.list_integrations()

    # Active connections
    active = [i for i in integrations if i.enabled]
    added = sum(1 for i in integrations if (parse_time(i.created_at) or now) >= start)

    # Checks today vs yesterday (local calendar days)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    finished = [r for r in store.list_runs(since=midnight - timedelta(days=max(days, 1)),
                                           limit=100000) if r["status"] != "running"]

    def started(r: dict[str, Any]) -> datetime:
        return parse_time(r["started_at"]).astimezone(now.tzinfo)  # type: ignore[union-attr]

    today = [r for r in finished if started(r) >= midnight]
    yesterday = [r for r in finished if midnight - timedelta(days=1) <= started(r) < midnight]

    # Integrity score: latest successful check per integration, vs. at period start
    scores_now, scores_then = [], []
    for integration in active:
        ok = [r for r in store.list_runs(integration_id=integration.id, limit=100000)
              if r["status"] in ("passed", "failed")]
        if not ok:
            continue
        scores_now.append(ok[0]["integrity_score"])
        before = [r for r in ok if started(r) < start]
        scores_then.append((before[0] if before else ok[-1])["integrity_score"])
    score = round(sum(scores_now) / len(scores_now), 1) if scores_now else None
    score_then = round(sum(scores_then) / len(scores_then), 1) if scores_then else None

    # Open issues now vs. at period start
    open_now = store.query("SELECT COUNT(*) AS n FROM issues WHERE status='open'")[0]["n"]
    open_then = store.query(
        "SELECT COUNT(*) AS n FROM issues WHERE first_seen <= ? AND "
        "(resolved_at IS NULL OR resolved_at > ?)", (iso(start), iso(start)))[0]["n"]

    # Checks over time: hourly for one day, otherwise daily
    chart = []
    if days <= 1:
        first = now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=23)
        buckets = [(first + timedelta(hours=h), timedelta(hours=1), "%H:00") for h in range(24)]
    else:
        buckets = [(midnight - timedelta(days=d), timedelta(days=1), "%b %d")
                   for d in range(days - 1, -1, -1)]
    period_runs = [r for r in finished if started(r) >= buckets[0][0]]
    for begin, width, label in buckets:
        inside = [r for r in period_runs if begin <= started(r) < begin + width]
        chart.append({
            "label": begin.strftime(label).replace(" 0", " "),
            "start": iso(begin),
            "passed": sum(1 for r in inside if r["status"] == "passed"),
            "failed": sum(1 for r in inside if r["status"] in ("failed", "error")),
        })

    recent = [dict(r) for r in store.query(
        "SELECT i.id FROM issues i WHERE i.status='open' ORDER BY i.first_seen DESC, "
        "CASE i.severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 "
        "WHEN 'low' THEN 3 ELSE 4 END, i.id LIMIT 6")]
    recent_issues = [store.get_issue(r["id"]) for r in recent]
    top = store.list_issues(status="open", limit=1)

    return {
        "generated_at": iso(now),
        "period_days": days,
        "monitoring": {"scheduler_running": service.scheduler_running,
                       "live_clients": service.bus.subscriber_count},
        "kpis": {
            "active_connections": {"value": len(active), "added_in_period": added,
                                   "total": len(integrations)},
            "checks_today": {"value": len(today), "yesterday": len(yesterday),
                             "change_pct": _pct_change(len(today), len(yesterday))},
            "integrity_score": {"value": score,
                                "change_pp": (round(score - score_then, 1)
                                              if score is not None and score_then is not None
                                              else None)},
            "issues_open": {"value": open_now, "at_period_start": open_then,
                            "change_pct": _pct_change(open_now, open_then)},
        },
        "checks_over_time": chart,
        "connections": [connection_summary(service, i) for i in integrations],
        "recent_issues": recent_issues,
        "ai_highlight": top[0] if top else None,
    }
