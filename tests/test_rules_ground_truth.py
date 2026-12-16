"""The example business rules on the seeded mock data: every defect gets the
expected severity, and the quality gate, report and CLI exit codes follow."""

import json
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

import datasentinel.pipeline as pipeline_module
from datasentinel.__main__ import main
from datasentinel.config.loader import load_config
from datasentinel.mock_apis.destination_api import create_destination_app
from datasentinel.mock_apis.source_api import create_source_app
from datasentinel.pipeline import run_pipeline
from datasentinel.reporting.qa_report import build_report, render_text

ENV = {"SOURCE_API_KEY": "rules-source", "DESTINATION_API_TOKEN": "rules-dest"}
EXAMPLE = Path(__file__).parent.parent / "config" / "datasentinel.example.yaml"

# (sku, location) -> (severity, deciding rule)
EXPECTED = {
    ("SKU-1001", "SKU-1001-WHT.stock"): ("critical", "stock-dropped-to-zero"),
    ("SKU-1002", "price"): ("critical", "price-off-over-5-percent"),
    ("SKU-1003", "SKU-1003-44"): ("high", "default"),
    ("SKU-1004", "stock"): ("high", "stock-mismatch"),
    ("SKU-1005", "brand"): ("low", "brand-text-differs"),
    ("SKU-1006", "category"): ("medium", "wrong-category"),
    ("SKU-1008", "price"): ("high", "default"),            # null price: not a numeric rule
    ("SKU-1009", "stock"): ("medium", "default"),          # type mismatch
    ("SKU-1010", "-"): ("critical", "default"),
    ("SKU-1012", "sku"): ("low", "default"),
    ("SKU-9999", "-"): ("medium", "default"),
}


def _run(config):
    return run_pipeline(
        config,
        env=ENV,
        source_client=TestClient(create_source_app(ENV["SOURCE_API_KEY"])),
        destination_client=TestClient(create_destination_app(ENV["DESTINATION_API_TOKEN"])),
    )


@pytest.fixture(scope="module")
def setup():
    config = load_config(EXAMPLE)
    return config, _run(config)


def test_each_defect_gets_the_expected_severity(setup):
    _, run = setup
    found = {}
    for c in run.rules.items:
        d = c.discrepancy
        if d.sku == "SKU-1011":
            continue
        found[(d.sku, d.location)] = (c.severity.value, c.rule)
    assert found == EXPECTED


def test_duplicate_and_its_wrong_price(setup):
    _, run = setup
    got = sorted((c.discrepancy.type.value, c.severity.value)
                 for c in run.rules.items if c.discrepancy.sku == "SKU-1011")
    assert got == [("duplicate_sku", "high"), ("value_mismatch", "critical")]  # 15 -> 12: 20%


def test_quality_gate(setup):
    _, run = setup
    assert run.rules.summary() == {
        "verdict": "FAIL", "fail_on": "high", "blocking": 8, "highest_severity": "critical",
        "by_severity": {"critical": 4, "high": 4, "medium": 3, "low": 2, "info": 0},
        "suppressed": 0,
    }


def test_report_contains_severity(setup):
    config, run = setup
    report = build_report(config, run)
    assert report["report_version"] == 2
    assert report["quality_gate"]["verdict"] == "FAIL"
    assert report["rules_settings"]["fail_on"] == "high"
    assert len(report["discrepancies"]) == 13
    assert all({"severity", "rule", "reason", "suppressed"} <= d.keys()
               for d in report["discrepancies"])
    text = json.dumps(report)
    assert all(secret not in text for secret in ENV.values())


def test_text_report(setup):
    config, run = setup
    text = render_text(build_report(config, run))
    assert "verdict: FAIL  (8 issue(s) at or above 'high'; highest: critical)" in text
    assert "by severity: critical 4 | high 4 | medium 3 | low 2 | info 0" in text
    assert "[rule: price-off-over-5-percent]" in text
    assert "Fix first (critical): SKU-1001, SKU-1002, SKU-1010, SKU-1011" in text


def _config_with(tmp_path, **rules_changes):
    data = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    data["rules"].update(rules_changes)
    path = tmp_path / "cfg.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def test_accepting_a_known_issue(tmp_path):
    accept = {"name": "known-test-listing", "types": ["unexpected_in_destination"],
              "skus": ["SKU-9999"], "suppress": True}
    config = load_config(_config_with(tmp_path, rules=[accept]))
    run = _run(config)
    assert len(run.rules.items) == 13 and len(run.rules.active) == 12
    text = render_text(build_report(config, run))
    assert "accepted (suppressed by rules): 1" in text
    assert "accepted  unexpected_in_destination" in text


@pytest.fixture
def offline_pipeline(monkeypatch):
    """Make the CLI's compare run against the in-process mock apps."""
    monkeypatch.setattr(pipeline_module, "run_pipeline", lambda config: _run(config))


@pytest.mark.parametrize(
    ("extra_args", "exit_code"),
    [
        ([], 0),                              # report only, no gate
        (["--fail-on"], 3),                   # gate from YAML (high)
        (["--fail-on", "critical"], 3),
        (["--fail-on-discrepancy"], 3),
    ],
)
def test_cli_exit_codes(offline_pipeline, capsys, extra_args, exit_code):
    assert main(["compare", "--no-save", "--config", str(EXAMPLE), *extra_args]) == exit_code
    assert "verdict: FAIL" in capsys.readouterr().out


def test_cli_gate_passes_when_everything_is_accepted(offline_pipeline, tmp_path, capsys):
    path = _config_with(tmp_path, rules=[{"name": "accept-all", "suppress": True}])
    assert main(["compare", "--no-save", "--config", str(path), "--fail-on"]) == 0
    assert "verdict: PASS" in capsys.readouterr().out


def test_cli_rejects_unknown_level():
    with pytest.raises(SystemExit) as exc:
        main(["compare", "--fail-on", "urgent"])
    assert exc.value.code == 2
