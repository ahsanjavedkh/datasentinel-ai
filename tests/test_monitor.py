"""Phase 9, step 1: live monitoring (store, checks, issue lifecycle, scheduler, API).

Checks run against the in-process mock APIs with a controllable clock, so the tests
are fast, need no network, and can 'travel in time' to test the schedule."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import datasentinel.__main__ as cli
from datasentinel.connectors import ConnectorError
from datasentinel.mock_apis.data import DEFECTS, destination_items
from datasentinel.mock_apis.destination_api import create_destination_app
from datasentinel.mock_apis.source_api import create_source_app
from datasentinel.monitor import EventBus, MonitorService, Store
from datasentinel.monitor.api import create_app
from datasentinel.monitor.events import event_stream
from datasentinel.monitor.overview import overview
from datasentinel.monitor.scoring import integrity_score
from datasentinel.pipeline import run_pipeline

ENV = {"SOURCE_API_KEY": "mon-source", "DESTINATION_API_TOKEN": "mon-dest"}
EXAMPLE = Path(__file__).parent.parent / "config" / "datasentinel.example.yaml"
ALL_FINDINGS = 13
DASHBOARD = {"X-DataSentinel": "1"}  # header the React app sends on changes


class World:
    """The mock shop/marketplace (defects can change between checks) and a clock."""

    def __init__(self) -> None:
        self.defects: list[str] | None = None        # None = all 12 defects
        self.down = False
        self.now = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)

    def clock(self) -> datetime:
        return self.now

    def advance(self, minutes: float) -> None:
        self.now += timedelta(minutes=minutes)

    def pipeline(self, config):
        if self.down:
            raise ConnectorError("marketplace: cannot connect (connection refused)")
        return run_pipeline(
            config, env=ENV,
            source_client=TestClient(create_source_app(ENV["SOURCE_API_KEY"])),
            destination_client=TestClient(create_destination_app(
                ENV["DESTINATION_API_TOKEN"], items=destination_items(self.defects))),
        )


@pytest.fixture
def world():
    return World()


@pytest.fixture
def service(world):
    svc = MonitorService(Store(":memory:"), pipeline=world.pipeline, clock=world.clock)
    yield svc
    svc.shutdown()


@pytest.fixture
def integration(service):
    return service.register(EXAMPLE, interval_minutes=5)


def _open(service, integration):
    return service.store.list_issues(status="open", integration_id=integration.id)


# --- integrity score --------------------------------------------------------

def test_integrity_score(world):
    from datasentinel.config.loader import load_config
    config = load_config(EXAMPLE)
    buggy = integrity_score(world.pipeline(config))
    world.defects = []
    clean = integrity_score(world.pipeline(config))
    assert clean == 100.0
    assert 70.0 < buggy < 95.0


# --- integrations -----------------------------------------------------------

def test_register_names_and_ids(service, integration):
    assert integration.name == "source_shop → marketplace"
    assert integration.id == "source-shop-marketplace"
    again = service.register(EXAMPLE)
    assert again.id == "source-shop-marketplace-2"           # ids stay unique


def test_register_rejects_broken_config(service, tmp_path):
    from datasentinel.config.loader import ConfigError
    bad = tmp_path / "bad.yaml"
    bad.write_text("project: [", encoding="utf-8")
    with pytest.raises(ConfigError):
        service.register(bad)


# --- issue lifecycle --------------------------------------------------------

def test_first_check_opens_every_finding(service, integration):
    run = service.run_check(integration.id)
    assert run["status"] == "failed"
    assert run["discrepancies"] == ALL_FINDINGS and run["new_issues"] == ALL_FINDINGS
    assert run["severity_counts"] == {"critical": 4, "high": 4, "medium": 3, "low": 2,
                                      "info": 0}
    issues = _open(service, integration)
    assert len(issues) == ALL_FINDINGS
    assert issues[0]["severity"] == "critical"                # most severe first
    assert all(i["explanation"]["likely_cause"] for i in issues)
    assert all(i["explanation_source"] == "playbook" for i in issues)
    report = service.store.get_run(run["id"], with_report=True)["report"]
    assert report["summary"]["total_discrepancies"] == ALL_FINDINGS


def test_same_data_again_creates_nothing_new(service, integration, world):
    service.run_check(integration.id)
    world.advance(5)
    run = service.run_check(integration.id)
    assert (run["new_issues"], run["resolved_issues"]) == (0, 0)
    issues = _open(service, integration)
    assert len(issues) == ALL_FINDINGS
    assert all(i["occurrences"] == 2 for i in issues)
    assert all(i["first_seen"] < i["last_seen"] for i in issues)


def test_fixed_problem_is_resolved_and_can_come_back(service, integration, world):
    service.run_check(integration.id)
    world.defects = [d for d in DEFECTS if d != "price_mismatch"]
    world.advance(5)
    run = service.run_check(integration.id)
    assert run["resolved_issues"] == 1 and run["new_issues"] == 0
    (fixed,) = service.store.list_issues(status="resolved")
    assert (fixed["sku"], fixed["status"]) == ("SKU-1002", "resolved")
    assert fixed["resolved_at"] == world.now.isoformat(timespec="seconds")

    world.defects = None                                      # the price breaks again
    world.advance(5)
    run = service.run_check(integration.id)
    assert run["new_issues"] == 1
    assert len([i for i in _open(service, integration) if i["sku"] == "SKU-1002"]) == 1


def test_clean_data_resolves_everything_and_passes(service, integration, world):
    service.run_check(integration.id)
    world.defects = []
    world.advance(5)
    run = service.run_check(integration.id)
    assert run["status"] == "passed" and run["integrity_score"] == 100.0
    assert run["resolved_issues"] == ALL_FINDINGS
    assert _open(service, integration) == []


def test_api_outage_is_an_error_and_fixes_nothing(service, integration, world):
    service.run_check(integration.id)
    world.down = True
    world.advance(5)
    run = service.run_check(integration.id)
    assert run["status"] == "error" and "connection refused" in run["error"]
    assert len(_open(service, integration)) == ALL_FINDINGS   # nothing marked fixed


def test_events_are_published(service, integration, world):
    q = service.bus.subscribe()
    service.run_check(integration.id)
    types = []
    while not q.empty():
        types.append(q.get()["type"])
    assert types[0] == "run.started" and types[-1] == "run.finished"
    assert types.count("issue.new") == ALL_FINDINGS


# --- schedule ---------------------------------------------------------------

def test_schedule_due_and_interval(service, integration, world):
    assert [i.id for i in service.due_integrations()] == [integration.id]
    service.run_check(integration.id, trigger="schedule")
    assert service.due_integrations() == []
    world.advance(4.9)
    assert service.due_integrations() == []
    world.advance(0.2)
    assert [i.id for i in service.due_integrations()] == [integration.id]
    assert service.next_check_at(integration) is not None


def test_paused_integration_is_not_checked(service, integration):
    service.store.update_integration(integration.id, enabled=False)
    assert service.due_integrations() == []
    assert service.next_check_at(service.store.get_integration(integration.id)) is None


def test_tick_runs_due_checks_in_background(service, integration):
    assert service.tick() == [integration.id]
    service.shutdown(wait=True)                               # wait for the worker
    (run,) = service.store.list_runs()
    assert run["trigger"] == "schedule" and run["status"] == "failed"


def test_one_check_at_a_time_per_integration(service, integration):
    service._running.add(integration.id)
    assert service.run_check(integration.id) is None
    assert service.trigger_check(integration.id) is False
    assert service.trigger_check("unknown") is False


def test_interrupted_run_is_closed_on_restart(tmp_path, world):
    db = tmp_path / "m.db"
    store = Store(db)
    svc = MonitorService(store, pipeline=world.pipeline, clock=world.clock)
    integration = svc.register(EXAMPLE)
    store.start_run(integration.id, "schedule", world.now)    # never finished
    store.close()
    svc.shutdown()
    reopened = Store(db)
    (run,) = reopened.list_runs()
    assert (run["status"], run["error"]) == ("error", "interrupted")
    reopened.close()


# --- overview numbers -------------------------------------------------------

def test_overview_numbers(service, integration, world):
    service.run_check(integration.id)                         # yesterday 09:00
    world.advance(24 * 60)
    world.defects = [d for d in DEFECTS if d != "price_mismatch"]
    service.run_check(integration.id)                         # today 09:00
    world.advance(5)
    service.run_check(integration.id)

    data = overview(service, days=7, tz=UTC)
    k = data["kpis"]
    assert k["active_connections"] == {"value": 1, "added_in_period": 1, "total": 1}
    assert (k["checks_today"]["value"], k["checks_today"]["yesterday"]) == (2, 1)
    assert k["checks_today"]["change_pct"] == 100.0
    assert k["issues_open"]["value"] == ALL_FINDINGS - 1
    assert k["integrity_score"]["value"] > 70 and k["integrity_score"]["change_pp"] > 0
    assert len(data["checks_over_time"]) == 7
    assert sum(b["failed"] for b in data["checks_over_time"]) == 3
    (conn,) = data["connections"]
    assert conn["health"] == "warning" and conn["open_issues"] == ALL_FINDINGS - 1
    assert len(data["recent_issues"]) == 6
    assert data["ai_highlight"]["severity"] == "critical"


def test_overview_hourly_and_health_states(service, integration, world):
    data = overview(service, days=1, tz=UTC)
    assert len(data["checks_over_time"]) == 24
    assert data["connections"][0]["health"] == "pending"
    assert data["kpis"]["integrity_score"]["value"] is None
    world.down = True
    service.run_check(integration.id)
    assert overview(service, tz=UTC)["connections"][0]["health"] == "failing"
    world.down, world.defects = False, []
    world.advance(5)
    service.run_check(integration.id)
    assert overview(service, tz=UTC)["connections"][0]["health"] == "healthy"
    service.store.update_integration(integration.id, enabled=False)
    assert overview(service, tz=UTC)["connections"][0]["health"] == "paused"


# --- web API ----------------------------------------------------------------

@pytest.fixture
def api(service, integration):
    service.run_check(integration.id)
    return TestClient(create_app(service), headers=DASHBOARD)


def test_api_overview_and_integrations(api, integration):
    data = api.get("/api/overview?days=7").json()
    assert data["kpis"]["issues_open"]["value"] == ALL_FINDINGS
    (conn,) = api.get("/api/integrations").json()
    assert conn["id"] == integration.id and conn["data_types"] == ["Products"]
    assert api.get("/api/integrations/nope").status_code == 404
    assert api.get("/api/overview?days=0").status_code == 422


def test_api_issues_filters_and_detail(api):
    assert len(api.get("/api/issues").json()) == ALL_FINDINGS
    critical = api.get("/api/issues?severity=critical").json()
    assert len(critical) == 4
    found = api.get("/api/issues?q=sku-1002").json()
    assert {i["sku"] for i in found} == {"SKU-1002"}
    issue = api.get(f"/api/issues/{found[0]['id']}").json()
    assert issue["source_value"] == "89.5" and issue["explanation"]["suggested_fix"]
    assert api.get("/api/issues/99999").status_code == 404
    assert api.get("/api/issues?status=resolved").json() == []


def test_api_runs_and_report(api):
    (run,) = api.get("/api/runs").json()
    detail = api.get(f"/api/runs/{run['id']}").json()
    assert detail["report"]["summary"]["total_discrepancies"] == ALL_FINDINGS
    for secret in ENV.values():
        assert secret not in str(detail)


def test_api_run_now_and_change_integration(api, service, integration):
    assert api.post(f"/api/integrations/{integration.id}/run").json()["started"] is True
    service.shutdown(wait=True)
    assert len(api.get("/api/runs").json()) == 2
    changed = api.patch(f"/api/integrations/{integration.id}",
                        json={"enabled": False, "interval_minutes": 15}).json()
    assert changed["health"] == "paused" and changed["interval_minutes"] == 15
    assert api.patch(f"/api/integrations/{integration.id}",
                     json={"interval_minutes": 0}).status_code == 422
    assert api.post("/api/integrations/nope/run").status_code == 404


def test_api_add_and_delete_integration(api, tmp_path):
    added = api.post("/api/integrations", json={
        "config_path": str(EXAMPLE), "name": "Shop to Allegro",
        "source_platform": "woocommerce", "destination_platform": "allegro"})
    assert added.status_code == 201 and added.json()["id"] == "shop-to-allegro"
    assert added.json()["health"] == "pending"
    assert api.post("/api/integrations", json={"config_path": "x.txt"}).status_code == 422
    missing = api.post("/api/integrations", json={"config_path": str(tmp_path / "no.yaml")})
    assert missing.status_code == 422
    assert api.delete("/api/integrations/shop-to-allegro").status_code == 204
    assert len(api.get("/api/integrations").json()) == 1


def test_api_search(api):
    data = api.get("/api/search?q=marketplace").json()
    assert data["integrations"] and data["issues"]
    assert api.get("/api/search?q=").status_code == 422


def test_dashboard_files_are_served(service, tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<html>dashboard</html>", encoding="utf-8")
    (tmp_path / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    client = TestClient(create_app(service, static_dir=tmp_path), headers=DASHBOARD)
    assert "dashboard" in client.get("/").text
    assert "dashboard" in client.get("/issues/12").text       # React route
    assert client.get("/assets/app.js").text == "console.log(1)"
    assert client.get("/api/health").json()["status"] == "ok"
    assert client.get("/api/no-such-thing").status_code == 404   # never the page for /api


# --- live events ------------------------------------------------------------

def test_event_stream_format():
    bus = EventBus()
    stream = event_stream(bus, keepalive=0.01, limit=1)
    hello = next(stream)
    assert hello.startswith("event: hello")
    assert next(stream) == ": keepalive\n\n"
    bus.publish("run.finished", integration_id="x", status="passed")
    assert next(stream).startswith("event: run.finished\ndata: {")
    with pytest.raises(StopIteration):
        next(stream)
    assert bus.subscriber_count == 0


# --- serve command ----------------------------------------------------------

def test_serve_creates_first_integration(monkeypatch, tmp_path):
    calls = {}
    import uvicorn
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: calls.update(kw, app=app))
    assert cli._serve(EXAMPLE, tmp_path, "127.0.0.1", 8123, 2.0, monitor=False) == 0
    assert calls["port"] == 8123
    store = Store(tmp_path / "datasentinel.db")
    (integration,) = store.list_integrations()
    assert integration.interval_minutes == 2.0
    store.close()


def test_serve_with_broken_config(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("nope: 1", encoding="utf-8")
    assert cli._serve(bad, tmp_path, "127.0.0.1", 8124, 5.0, monitor=False) == 1


# --- AI investigation of one issue (fake Claude, no real API calls) ----------

class _FakeClaude:
    def __init__(self, answer=None, error=None):
        import json as _json
        from types import SimpleNamespace as NS
        self.calls = []
        text = _json.dumps(answer or {"likely_cause": "Stock job wrote 0 for WHT.",
                                      "suggested_fix": "Re-send stock.", "checks": ["Job log"],
                                      "confidence": "high"})
        self._error = error
        self._message = NS(stop_reason="end_turn", model="claude-opus-5-5",
                           content=[NS(type="text", text=text)])
        self.beta = NS(messages=NS(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        if self._error:
            raise self._error
        return self._message


def _service_with(world, **kwargs):
    svc = MonitorService(Store(":memory:"), pipeline=world.pipeline, clock=world.clock,
                         **kwargs)
    integration = svc.register(EXAMPLE)
    svc.run_check(integration.id)
    return svc


def _issue(svc, sku):
    return next(i for i in svc.store.list_issues() if i["sku"] == sku)


def test_investigate_without_key_uses_playbook(world):
    svc = _service_with(world, env={})
    issue = svc.investigate_issue(_issue(svc, "SKU-1001")["id"])
    assert issue["explanation_source"] == "playbook"
    assert "ANTHROPIC_API_KEY is not set" in issue["explanation"]["note"]
    assert issue["explanation"]["investigated_at"]
    svc.shutdown()


def test_investigate_with_claude(world):
    fake = _FakeClaude()
    svc = _service_with(world, env={"ANTHROPIC_API_KEY": "sk-test"}, claude_client=fake)
    before = _issue(svc, "SKU-1001")
    issue = svc.investigate_issue(before["id"])
    assert issue["explanation_source"] == "claude"
    assert issue["explanation"]["likely_cause"] == "Stock job wrote 0 for WHT."
    assert issue["explanation"]["model"] == "claude-opus-5-5"
    assert (issue["severity"], issue["status"]) == (before["severity"], before["status"])
    sent = fake.calls[0]["messages"][0]["content"]
    assert "SKU-1001-WHT" in sent and "sk-test" not in sent
    svc.shutdown()


def test_investigate_claude_failure_falls_back(world):
    import anthropic
    import httpx2
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    fake = _FakeClaude(error=anthropic.APITimeoutError(request=request))
    svc = _service_with(world, env={"ANTHROPIC_API_KEY": "sk-test"}, claude_client=fake)
    issue = svc.investigate_issue(_issue(svc, "SKU-1002")["id"])
    assert issue["explanation_source"] == "playbook"
    assert "in time" in issue["explanation"]["note"]
    assert svc.investigate_issue(99999) is None
    svc.shutdown()


def test_finding_rebuilt_from_issue(world):
    from datasentinel.monitor.service import _finding
    svc = _service_with(world)
    variant = _finding(_issue(svc, "SKU-1001")).discrepancy
    assert (variant.variant_sku, variant.field) == ("SKU-1001-WHT", "stock")
    missing = _finding(_issue(svc, "SKU-1010")).discrepancy
    assert missing.variant_sku is None and missing.type.value == "missing_in_destination"
    svc.shutdown()


def test_api_investigate_and_notifications(world):
    svc = _service_with(world, env={})
    client = TestClient(create_app(svc), headers=DASHBOARD)
    issue_id = _issue(svc, "SKU-1004")["id"]
    body = client.post(f"/api/issues/{issue_id}/investigate?provider=playbook").json()
    assert body["explanation_source"] == "playbook" and body["explanation"]["note"] is None
    assert client.post("/api/issues/99999/investigate").status_code == 404
    assert client.post(f"/api/issues/{issue_id}/investigate?provider=gpt").status_code == 422

    world.defects = [d for d in DEFECTS if d != "price_mismatch"]
    world.advance(5)
    svc.run_check(svc.store.list_integrations()[0].id)
    world.down = True
    world.advance(5)
    svc.run_check(svc.store.list_integrations()[0].id)
    notes = client.get("/api/notifications").json()
    kinds = [n["kind"] for n in notes]
    assert kinds[0] == "check.error"                         # newest first
    assert kinds.count("issue.resolved") == 1
    assert kinds.count("issue.new") == 8                     # critical + high only
    assert all(n["at"] for n in notes)
    world.advance(48 * 60)
    assert client.get("/api/notifications?hours=24").json() == []
    svc.shutdown()
