"""Phase 9, step 4: report downloads, issue export, settings, AI key and severity rules."""

import csv
import io
import json
import xml.etree.ElementTree as ET  # noqa: S405 - parsing our own output in tests
from pathlib import Path

import pytest
from dotenv import dotenv_values
from fastapi.testclient import TestClient

from datasentinel.config.loader import load_config
from datasentinel.connectors import ConnectorError
from datasentinel.mock_apis.destination_api import create_destination_app
from datasentinel.mock_apis.source_api import create_source_app
from datasentinel.monitor import MonitorService, Store
from datasentinel.monitor.api import create_app
from datasentinel.monitor.setup import SecretStore, SetupService
from datasentinel.pipeline import run_pipeline
from datasentinel.reporting.exports import findings_csv, issues_csv, junit_xml

ENV = {"SOURCE_API_KEY": "k1", "DESTINATION_API_TOKEN": "k2"}
EXAMPLE = Path(__file__).parent.parent / "config" / "datasentinel.example.yaml"
DASHBOARD = {"X-DataSentinel": "1"}


class World:
    down = False

    def pipeline(self, config):
        if self.down:
            raise ConnectorError("marketplace: connection refused")
        return run_pipeline(config, env=ENV,
                            source_client=TestClient(create_source_app("k1")),
                            destination_client=TestClient(create_destination_app("k2")))


@pytest.fixture
def world():
    return World()


@pytest.fixture
def ctx(tmp_path, world):
    environ = dict(ENV)
    service = MonitorService(Store(tmp_path / "db.sqlite"), pipeline=world.pipeline)
    setup = SetupService(service, connections_dir=tmp_path / "config" / "connections",
                         secrets=SecretStore(tmp_path / ".env", environ))
    integration = service.register(EXAMPLE, name="Shop → Marketplace")
    run = service.run_check(integration.id)
    api = TestClient(create_app(service, setup=setup), headers=DASHBOARD)
    yield api, service, integration, run, environ, tmp_path
    service.shutdown()


def _rows(text: str) -> list[dict[str, str]]:
    assert text.startswith("﻿")
    return list(csv.DictReader(io.StringIO(text[1:])))


# --- formats ------------------------------------------------------------------

def test_csv_neutralises_spreadsheet_formulas():
    report = {"discrepancies": [{
        "sku": "=HYPERLINK(\"http://x\")", "severity": "high", "type": "value_mismatch",
        "variant_sku": None, "field": "name", "source_value": "+1", "destination_value": {"a": 1},
        "detail": "-bad", "rule": "r", "suppressed": False}]}
    row = _rows(findings_csv(report))[0]
    assert row["sku"].startswith("'=") and row["source_value"] == "'+1"
    assert row["detail"] == "'-bad" and row["destination_value"] == '{"a": 1}'
    assert row["variant_sku"] == "" and row["accepted"] == "no"


def test_junit_fails_products_at_the_gate_and_reports_errors(ctx):
    _, service, integration, run, _, _ = ctx
    full = service.store.get_run(run["id"], with_report=True)
    root = ET.fromstring(junit_xml(full, "Shop"))  # noqa: S314
    suite = root.find("testsuite")
    cases = {c.get("name"): c for c in suite.findall("testcase")}
    assert int(suite.get("tests")) == len(cases) >= 12
    assert cases["SKU-1002"].find("failure") is not None          # critical price
    assert cases["SKU-1007"].find("failure") is None              # clean
    assert cases["SKU-1007"].find("system-out") is None
    assert cases["SKU-1005"].find("failure") is None              # only a low brand finding
    assert "brand" in cases["SKU-1005"].find("system-out").text
    assert int(suite.get("failures")) == sum(c.find("failure") is not None
                                             for c in cases.values())
    error = junit_xml({"status": "error", "error": "down <&>", "started_at": "t",
                       "duration_ms": 5}, "Shop")
    err_suite = ET.fromstring(error).find("testsuite")  # noqa: S314
    assert err_suite.get("errors") == "1"
    assert err_suite.find("testcase/error").get("message") == "down <&>"


# --- downloads -----------------------------------------------------------------

def test_run_downloads_in_every_format(ctx):
    api, _, _, run, _, _ = ctx
    base = f"/api/runs/{run['id']}/download"
    as_json = api.get(base)
    assert as_json.headers["content-disposition"] == \
        f'attachment; filename="datasentinel-check-{run["id"]}.json"'
    assert len(as_json.json()["discrepancies"]) == 13
    assert len(_rows(api.get(f"{base}?format=csv").text)) == 13
    assert "Fix first (critical)" in api.get(f"{base}?format=text").text
    assert api.get(f"{base}?format=junit").text.startswith("<?xml")
    assert api.get(f"{base}?format=pdf").status_code == 422
    assert api.get("/api/runs/999/download").status_code == 404


def test_error_run_has_junit_but_no_report(ctx, world):
    api, service, integration, _, _, _ = ctx
    world.down = True
    bad = service.run_check(integration.id)
    base = f"/api/runs/{bad['id']}/download"
    assert api.get(base).status_code == 404
    assert "connection refused" in api.get(f"{base}?format=junit").text


def test_runs_list_names_the_connection_and_filters_by_status(ctx, world):
    api, service, integration, _, _, _ = ctx
    world.down = True
    service.run_check(integration.id)
    runs = api.get("/api/runs").json()
    assert [r["status"] for r in runs] == ["error", "failed"]
    assert runs[0]["integration_name"] == "Shop → Marketplace"
    assert [r["status"] for r in api.get("/api/runs?status=failed").json()] == ["failed"]


def test_issue_export(ctx):
    api, *_ = ctx
    rows = _rows(api.get("/api/export/issues.csv?status=open").text)
    assert len(rows) == 13 and rows[0]["connection"] == "Shop → Marketplace"
    assert {r["severity"] for r in rows} >= {"critical", "high"}
    only = _rows(api.get("/api/export/issues.csv?severity=critical").text)
    assert {r["severity"] for r in only} == {"critical"}
    assert issues_csv([]).count("\n") == 1


# --- settings ------------------------------------------------------------------

def test_settings_and_ai_key_never_echo_the_key(ctx):
    api, _, integration, _, environ, tmp_path = ctx
    data = api.get("/api/settings").json()
    assert data["ai"]["key_set"] is False and data["ai"]["key_env"] == "ANTHROPIC_API_KEY"
    assert data["ai"]["connections"] == [{"id": integration.id, "name": "Shop → Marketplace",
                                          "provider": "auto"}]
    saved = api.put("/api/settings/ai-key", json={"key": "sk-ant-secret"})
    assert saved.json() == {"key_env": "ANTHROPIC_API_KEY", "key_set": True}
    assert "sk-ant-secret" not in api.get("/api/settings").text
    text = api.get("/api/settings").text
    for private in (str(tmp_path), tmp_path.as_posix(), str(Path.home()), Path.home().as_posix()):
        assert json.dumps(private)[1:-1] not in text  # no full folder locations
    assert dotenv_values(tmp_path / ".env")["ANTHROPIC_API_KEY"] == "sk-ant-secret"
    assert environ["ANTHROPIC_API_KEY"] == "sk-ant-secret"
    assert api.put("/api/settings/ai-key", json={"key": "a\nb"}).status_code == 422
    assert api.put("/api/settings/ai-key", json={"key": ""}).json()["key_set"] is False
    assert "ANTHROPIC_API_KEY" not in dotenv_values(tmp_path / ".env")
    assert "ANTHROPIC_API_KEY" not in environ


def test_rules_can_be_changed_and_are_validated(ctx):
    api, service, integration, _, _, tmp_path = ctx
    current = api.get(f"/api/connections/{integration.id}/rules").json()
    assert current["managed"] is False and "price" in current["fields"]
    rules = current["rules"]
    assert rules["fail_on"] == "high"
    for rule in rules["rules"]:
        if rule["name"] == "brand-text-differs":
            rule["severity"] = "high"
    rules["fail_on"] = "critical"
    response = api.put(f"/api/connections/{integration.id}/rules",
                       json={"rules": rules, "investigation": {"provider": "playbook"}})
    assert response.status_code == 200, response.text
    assert response.json()["investigation"]["provider"] == "playbook"
    moved = service.store.get_integration(integration.id)
    assert Path(moved.config_path).parent == tmp_path / "config" / "connections"
    config = load_config(Path(moved.config_path))
    assert config.rules.fail_on.value == "critical"
    assert {r.name: r.severity.value for r in config.rules.rules
            if r.severity}["brand-text-differs"] == "high"
    assert config.mapping == load_config(EXAMPLE).mapping            # rest unchanged

    bad = {**rules, "rules": [*rules["rules"], {"name": "x", "fields": ["colour"],
                                                 "severity": "low"}]}
    refused = api.put(f"/api/connections/{integration.id}/rules", json={"rules": bad})
    assert refused.status_code == 422 and "colour" in refused.json()["detail"]
    service.shutdown()
    assert json.loads(json.dumps(api.get("/api/settings").json()))  # still readable


def test_settings_never_show_full_paths(tmp_path):
    from datasentinel.monitor.paths import display_path

    assert display_path(tmp_path / ".env", base=tmp_path) == ".env"
    assert display_path(tmp_path / "config" / "connections", base=tmp_path) == "config/connections"
    outside = tmp_path.parent / "elsewhere" / "datasentinel.db"
    assert display_path(outside, base=tmp_path) == "datasentinel.db"
