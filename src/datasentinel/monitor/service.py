"""Live monitoring: run checks for each integration on its own timer and track issues.

A check is the normal deterministic pipeline (fetch, map, compare, classify). After
each successful check the open issues are reconciled with what was found:

- a finding that was not open before becomes a NEW issue (with first_seen),
- a finding that is still there updates the open issue (last_seen, occurrences),
- an open issue that is no longer found is RESOLVED (resolved_at),
- accepted (suppressed) findings are not tracked as issues.

A check that cannot run (API down, bad key, bad config) is recorded as an error run
and leaves the issues untouched: nothing is "fixed" just because an API was down.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from datasentinel.comparison.models import Discrepancy, Side
from datasentinel.config.loader import ConfigError, load_config
from datasentinel.config.models import DataSentinelConfig
from datasentinel.connectors import ConnectorError
from datasentinel.core.enums import DiscrepancyType, Severity
from datasentinel.core.logging import get_logger
from datasentinel.investigation import (
    InvestigationError,
    PlaybookInvestigator,
    ProductCase,
    build_investigator,
)
from datasentinel.mapping.models import to_jsonable
from datasentinel.monitor.events import EventBus
from datasentinel.monitor.scoring import integrity_score
from datasentinel.monitor.store import Integration, Store, iso, parse_time, utcnow
from datasentinel.pipeline import PipelineError, RunResult, run_pipeline
from datasentinel.reporting.qa_report import build_report
from datasentinel.rules import ClassifiedDiscrepancy

log = get_logger("monitor")

Pipeline = Callable[[DataSentinelConfig], RunResult]
Clock = Callable[[], datetime]


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:48] or "integration"


def issue_key(item: ClassifiedDiscrepancy) -> str:
    d = item.discrepancy
    return f"{d.sku or '?'}|{d.type.value}|{d.location}"


class MonitorService:
    def __init__(self, store: Store, *, pipeline: Pipeline = run_pipeline,
                 clock: Clock = utcnow, bus: EventBus | None = None,
                 max_workers: int = 2, env: Mapping[str, str] | None = None,
                 claude_client: object | None = None) -> None:
        self.store = store
        self.bus = bus or EventBus()
        self._pipeline = pipeline
        self._clock = clock
        self._running: set[str] = set()
        self._lock = threading.Lock()
        self._executor = ThreadPoolExecutor(max_workers=max_workers,
                                            thread_name_prefix="ds-check")
        self._stop = threading.Event()
        self._scheduler: threading.Thread | None = None
        self._playbook = PlaybookInvestigator()
        self._env = env              # None: os.environ (where ANTHROPIC_API_KEY lives)
        self._claude_client = claude_client  # tests inject a fake Claude client

    # -- integrations -----------------------------------------------------
    def register(self, config_path: Path | str, *, name: str | None = None,
                 integration_id: str | None = None, interval_minutes: float = 5.0,
                 source_platform: str = "custom", destination_platform: str = "custom",
                 data_types: str = "Products") -> Integration:
        """Add an integration after checking that its YAML is valid."""
        config = load_config(Path(config_path))
        name = name or f"{config.source.name} → {config.destination.name}"
        base = slugify(integration_id or name)
        new_id, n = base, 2
        while self.store.get_integration(new_id):
            new_id, n = f"{base}-{n}", n + 1
        integration = self.store.add_integration(Integration(
            id=new_id, name=name, config_path=str(config_path),
            source_platform=source_platform, destination_platform=destination_platform,
            data_types=data_types, interval_minutes=interval_minutes,
        ))
        self.bus.publish("integration.added", integration_id=integration.id)
        return integration

    def is_running(self, integration_id: str) -> bool:
        with self._lock:
            return integration_id in self._running

    # -- one check --------------------------------------------------------
    def run_check(self, integration_id: str, trigger: str = "manual") -> dict[str, Any] | None:
        """Run one check now (blocking). Returns the finished run, or None if busy/unknown."""
        integration = self.store.get_integration(integration_id)
        if integration is None:
            return None
        with self._lock:
            if integration_id in self._running:
                return None
            self._running.add(integration_id)
        try:
            return self._run(integration, trigger)
        finally:
            with self._lock:
                self._running.discard(integration_id)

    def trigger_check(self, integration_id: str, trigger: str = "manual") -> bool:
        """Start a check in the background. False if it is already running or unknown."""
        if self.store.get_integration(integration_id) is None or self.is_running(integration_id):
            return False
        self._executor.submit(self._safe_run, integration_id, trigger)
        return True

    def _safe_run(self, integration_id: str, trigger: str) -> None:
        try:
            self.run_check(integration_id, trigger)
        except Exception:  # pragma: no cover - a bug must not kill the worker thread
            log.exception("check for %s crashed", integration_id)

    def _run(self, integration: Integration, trigger: str) -> dict[str, Any]:
        started = self._clock()
        run_id = self.store.start_run(integration.id, trigger, started)
        self.bus.publish("run.started", integration_id=integration.id, run_id=run_id,
                         trigger=trigger)
        t0 = time.perf_counter()
        try:
            config = load_config(Path(integration.config_path))
            result = self._pipeline(config)
        except (ConfigError, ConnectorError, PipelineError) as exc:
            self.store.finish_run(run_id, status="error", error=str(exc),
                                  finished_at=iso(self._clock()),
                                  duration_ms=int((time.perf_counter() - t0) * 1000))
            log.warning("%s: check failed: %s", integration.name, exc)
            run = self.store.get_run(run_id)
            self.bus.publish("run.finished", integration_id=integration.id, run_id=run_id,
                             status="error", error=str(exc))
            return run  # type: ignore[return-value]

        finished = self._clock()
        new, resolved = self._reconcile(integration, result, run_id, finished)
        counts = result.rules.counts_by_severity()
        summary = result.comparison.summary()
        status = "passed" if result.rules.passed else "failed"
        self.store.finish_run(
            run_id, status=status, finished_at=iso(finished),
            duration_ms=int((time.perf_counter() - t0) * 1000),
            source_products=summary["source_products"],
            destination_products=summary["destination_products"],
            matched=summary["matched_skus"], clean=summary["clean_skus"],
            discrepancies=len(result.rules.active),
            integrity_score=integrity_score(result),
            new_issues=len(new), resolved_issues=len(resolved),
            report=build_report(config, result, now=lambda: finished),
            **{s: counts.get(s, 0) for s in ("critical", "high", "medium", "low", "info")},
        )
        for issue_id in new:
            self.bus.publish("issue.new", integration_id=integration.id, issue_id=issue_id)
        for issue_id in resolved:
            self.bus.publish("issue.resolved", integration_id=integration.id, issue_id=issue_id)
        run = self.store.get_run(run_id)
        self.bus.publish("run.finished", integration_id=integration.id, run_id=run_id,
                         status=status, new_issues=len(new), resolved_issues=len(resolved))
        log.info("%s: %s, %d open finding(s), %d new, %d resolved", integration.name,
                 status, len(result.rules.active), len(new), len(resolved))
        return run  # type: ignore[return-value]

    def _reconcile(self, integration: Integration, result: RunResult, run_id: int,
                   now: datetime) -> tuple[list[int], list[int]]:
        open_before = self.store.open_issues(integration.id)
        current: dict[str, ClassifiedDiscrepancy] = {}
        for item in result.rules.active:
            current.setdefault(issue_key(item), item)

        cases = _cases_by_sku(result)
        new_ids: list[int] = []
        resolved_ids: list[int] = []
        stamp = iso(now)
        with self.store.transaction() as db:
            for key, item in current.items():
                d = item.discrepancy
                values = (item.severity.value, item.rule, d.detail,
                          json.dumps(to_jsonable(d.source_value), default=str),
                          json.dumps(to_jsonable(d.destination_value), default=str))
                if key in open_before:
                    db.execute(
                        "UPDATE issues SET severity=?, rule=?, detail=?, source_value=?, "
                        "destination_value=?, last_seen=?, last_run_id=?, "
                        "occurrences=occurrences+1 WHERE id=?",
                        (*values, stamp, run_id, open_before[key]["id"]))
                    continue
                explanation = self._playbook.explain(
                    ProductCase(d.sku or "?", result.source.mapping.api_name,
                                result.destination.mapping.api_name, (item,),
                                *cases.get(d.sku, ((), ()))))
                cur = db.execute(
                    "INSERT INTO issues (integration_id, issue_key, sku, type, field, location, "
                    "severity, rule, detail, source_value, destination_value, status, "
                    "first_seen, last_seen, first_run_id, last_run_id, explanation_json, "
                    "explanation_source) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', "
                    "?, ?, ?, ?, ?, 'playbook')",
                    (integration.id, key, d.sku, d.type.value, d.field, d.location, *values,
                     stamp, stamp, run_id, run_id,
                     json.dumps(explanation.model_dump(mode="json"))))
                new_ids.append(int(cur.lastrowid))
            for key, row in open_before.items():
                if key not in current:
                    db.execute("UPDATE issues SET status='resolved', resolved_at=?, "
                               "last_run_id=? WHERE id=?", (stamp, run_id, row["id"]))
                    resolved_ids.append(int(row["id"]))
        return new_ids, resolved_ids

    # -- AI investigation of one issue -------------------------------------
    def investigate_issue(self, issue_id: int,
                          provider: str | None = None) -> dict[str, Any] | None:
        """Explain one stored issue (Claude if available, else the playbook) and save it.

        Uses the integration's `investigation` settings. Like Phase 8 it only explains:
        the issue's severity and status are never changed.
        """
        issue = self.store.get_issue(issue_id)
        if issue is None:
            return None
        integration = self.store.get_integration(issue["integration_id"])
        settings = None
        try:
            config = load_config(Path(integration.config_path))  # type: ignore[union-attr]
            settings = config.investigation
            names = (config.source.name, config.destination.name)
        except ConfigError:
            names = ("source", "destination")
        from datasentinel.config.models import InvestigationConfig

        settings = settings or InvestigationConfig()
        if provider:
            settings = settings.model_copy(update={"provider": provider})
        investigator, note = build_investigator(
            settings, env=os.environ if self._env is None else self._env,
            client=self._claude_client)
        case = ProductCase(issue["sku"] or "?", *names, (_finding(issue),))
        source, model = investigator.source, getattr(investigator, "model", None)
        try:
            explanation = investigator.explain(case)
        except InvestigationError as exc:
            explanation = self._playbook.explain(case)
            source, model = "playbook", None
            note = f"Claude: {exc}; playbook used instead"
        saved = {**explanation.model_dump(mode="json"), "model": model, "note": note,
                 "investigated_at": iso(self._clock())}
        self.store.set_explanation(issue_id, saved, source)
        self.bus.publish("issue.investigated", integration_id=issue["integration_id"],
                         issue_id=issue_id, source=source)
        return self.store.get_issue(issue_id)

    # -- notifications ----------------------------------------------------
    def notifications(self, hours: float = 24, limit: int = 50) -> list[dict[str, Any]]:
        """What happened recently: new serious issues, fixes and failed checks."""
        since = iso(self._clock() - timedelta(hours=hours))
        items: list[dict[str, Any]] = []
        for row in self.store.query(
                "SELECT i.id, i.sku, i.type, i.severity, i.detail, i.first_seen, "
                "i.resolved_at, i.status, g.name FROM issues i JOIN integrations g "
                "ON g.id = i.integration_id WHERE (i.first_seen >= ? AND i.severity IN "
                "('critical', 'high')) OR i.resolved_at >= ?", (since, since)):
            if row["first_seen"] >= since and row["severity"] in ("critical", "high"):
                items.append({"id": f"new-{row['id']}", "kind": "issue.new",
                              "severity": row["severity"], "at": row["first_seen"],
                              "title": f"New {row['severity']} issue: {row['sku']}",
                              "message": row["detail"], "integration": row["name"],
                              "issue_id": row["id"]})
            if row["resolved_at"] and row["resolved_at"] >= since:
                items.append({"id": f"fixed-{row['id']}", "kind": "issue.resolved",
                              "severity": row["severity"], "at": row["resolved_at"],
                              "title": f"Resolved: {row['sku']}",
                              "message": row["detail"], "integration": row["name"],
                              "issue_id": row["id"]})
        for row in self.store.query(
                "SELECT r.id, r.started_at, r.error, g.name FROM runs r JOIN integrations g "
                "ON g.id = r.integration_id WHERE r.status = 'error' AND r.started_at >= ?",
                (since,)):
            items.append({"id": f"error-{row['id']}", "kind": "check.error",
                          "severity": "critical", "at": row["started_at"],
                          "title": f"Check failed: {row['name']}", "message": row["error"],
                          "integration": row["name"], "run_id": row["id"]})
        items.sort(key=lambda n: n["at"], reverse=True)
        return items[:limit]

    # -- scheduler --------------------------------------------------------
    def due_integrations(self, now: datetime | None = None) -> list[Integration]:
        now = now or self._clock()
        due = []
        for integration in self.store.list_integrations():
            if not integration.enabled or self.is_running(integration.id):
                continue
            last = self.store.last_run(integration.id, finished_only=False)
            last_start = parse_time(last["started_at"]) if last else None
            if last_start is None or now - last_start >= timedelta(
                    minutes=integration.interval_minutes):
                due.append(integration)
        return due

    def next_check_at(self, integration: Integration) -> str | None:
        if not integration.enabled:
            return None
        last = self.store.last_run(integration.id, finished_only=False)
        if not last:
            return iso(self._clock())
        start = parse_time(last["started_at"])
        return iso(start + timedelta(minutes=integration.interval_minutes))  # type: ignore[operator]

    def tick(self) -> list[str]:
        """Start every due check; returns their integration ids."""
        started = []
        for integration in self.due_integrations():
            if self.trigger_check(integration.id, trigger="schedule"):
                started.append(integration.id)
        return started

    def start_scheduler(self, poll_seconds: float = 2.0) -> None:
        if self._scheduler and self._scheduler.is_alive():
            return
        self._stop.clear()

        def loop() -> None:
            while not self._stop.is_set():
                try:
                    self.tick()
                except Exception:  # pragma: no cover
                    log.exception("scheduler tick failed")
                self._stop.wait(poll_seconds)

        self._scheduler = threading.Thread(target=loop, name="ds-scheduler", daemon=True)
        self._scheduler.start()
        log.info("live monitoring started")

    @property
    def scheduler_running(self) -> bool:
        return bool(self._scheduler and self._scheduler.is_alive() and not self._stop.is_set())

    def shutdown(self, wait: bool = True) -> None:
        self._stop.set()
        if self._scheduler:
            self._scheduler.join(timeout=5)
        self._executor.shutdown(wait=wait, cancel_futures=True)


def _finding(issue: dict[str, Any]) -> ClassifiedDiscrepancy:
    """Rebuild a classified finding from a stored issue (for explanations)."""
    location, field = issue["location"], issue["field"]
    variant = None
    if location not in ("-", field, "sku"):
        variant = location[: -len(field) - 1] if field and location.endswith(f".{field}") \
            else location
    d = Discrepancy(type=DiscrepancyType(issue["type"]), sku=issue["sku"], side=Side.BOTH,
                    detail=issue["detail"], field=field, variant_sku=variant,
                    source_value=issue["source_value"],
                    destination_value=issue["destination_value"])
    return ClassifiedDiscrepancy(d, Severity(issue["severity"]), issue["rule"] or "default")


def _cases_by_sku(result: RunResult) -> dict[str, tuple[tuple, tuple]]:
    out: dict[str, tuple[tuple, tuple]] = {}
    skus = {p.sku for p in result.source.mapping.products} | {
        p.sku for p in result.destination.mapping.products}
    for sku in skus:
        out[sku] = (tuple(p for p in result.source.mapping.products if p.sku == sku),
                    tuple(p for p in result.destination.mapping.products if p.sku == sku))
    return out
