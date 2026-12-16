"""End-to-end QA scenarios (Phase 7).

Each scenario starts real mock API servers on free ports (real sockets, real
HTTP), with a chosen set of data defects or transport faults, then runs the
real CLI commands exactly as a user or a CI pipeline would. Exit codes:
0 = gate passed, 3 = data checks failed, 1 = the run itself failed.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
import yaml

from datasentinel.__main__ import main
from datasentinel.mock_apis.data import destination_items
from datasentinel.mock_apis.destination_api import create_destination_app
from datasentinel.mock_apis.faults import FaultConfig
from datasentinel.mock_apis.server import free_port, serve_in_background
from datasentinel.mock_apis.source_api import create_source_app
from datasentinel.qa_suite import SUITE_DIR

pytestmark = pytest.mark.e2e

KEY = "e2e-source-key-7f3a"
TOKEN = "e2e-destination-token-9c1d"
EXAMPLE = Path(__file__).parent.parent / "config" / "datasentinel.example.yaml"
FAST_RETRY = {"max_attempts": 3, "backoff_seconds": 0.01, "max_backoff_seconds": 0.05}


@pytest.fixture(autouse=True)
def credentials(monkeypatch):
    monkeypatch.setenv("SOURCE_API_KEY", KEY)
    monkeypatch.setenv("DESTINATION_API_TOKEN", TOKEN)


def _write_config(folder: Path, source_url: str, destination_url: str, *,
                  retry: dict | None = None, timeout: float | None = None) -> Path:
    data = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    for side, url in (("source", source_url), ("destination", destination_url)):
        data[side]["base_url"] = url
        data[side]["retry"] = retry or FAST_RETRY
        if timeout is not None:
            data[side]["timeout_seconds"] = timeout
    path = folder / "datasentinel.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


@contextmanager
def live_apis(folder: Path, *, defects=None, source_faults: FaultConfig | None = None,
              destination_faults: FaultConfig | None = None, **config_options) -> Iterator[Path]:
    """Start both mock APIs and yield a config file pointing at them."""
    source = create_source_app(KEY, faults=source_faults)
    destination = create_destination_app(TOKEN, faults=destination_faults,
                                         items=destination_items(defects))
    with serve_in_background(source) as source_url, \
            serve_in_background(destination) as destination_url:
        yield _write_config(folder, source_url, destination_url, **config_options)


def _compare(config: Path, *extra: str) -> int:
    return main(["compare", "--no-save", "--config", str(config), *extra])


def _severity_line(severity: str, kind: str) -> re.Pattern[str]:
    return re.compile(rf"^\s+{severity}\s+{kind}\s", re.MULTILINE)


# --- data scenarios --------------------------------------------------------

def test_clean_sync_passes_the_gate(tmp_path, capsys):
    with live_apis(tmp_path, defects=[]) as config:
        assert _compare(config, "--fail-on") == 0
    out = capsys.readouterr().out
    assert "verdict: PASS" in out
    assert "discrepancies: 0" in out
    assert "matched SKUs: 12 | clean: 12" in out


def test_buggy_sync_fails_the_gate(tmp_path, capsys):
    with live_apis(tmp_path) as config:
        assert _compare(config, "--fail-on") == 3
    out = capsys.readouterr().out
    assert "discrepancies: 13" in out
    assert "verdict: FAIL" in out


# defect -> (exit code with --fail-on, discrepancies, severity, discrepancy type)
SINGLE_DEFECTS = {
    "price_mismatch": (3, 1, "CRITICAL", "value_mismatch"),
    "variant_stock_mismatch": (3, 1, "CRITICAL", "value_mismatch"),
    "missing_in_destination": (3, 1, "CRITICAL", "missing_in_destination"),
    "duplicate_sku": (3, 2, "CRITICAL", "value_mismatch"),
    "stock_mismatch": (3, 1, "HIGH", "value_mismatch"),
    "missing_variant": (3, 1, "HIGH", "missing_variant"),
    "null_value": (3, 1, "HIGH", "null_value"),
    "category_mismatch": (0, 1, "MEDIUM", "value_mismatch"),
    "type_mismatch": (0, 1, "MEDIUM", "type_mismatch"),
    "unexpected_in_destination": (0, 1, "MEDIUM", "unexpected_in_destination"),
    "brand_mismatch": (0, 1, "LOW", "value_mismatch"),
    "sku_format_mismatch": (0, 1, "LOW", "sku_format_mismatch"),
}


@pytest.mark.parametrize("defect", list(SINGLE_DEFECTS))
def test_single_defect(defect, tmp_path, capsys):
    exit_code, count, severity, kind = SINGLE_DEFECTS[defect]
    with live_apis(tmp_path, defects=[defect]) as config:
        assert _compare(config, "--fail-on") == exit_code
    out = capsys.readouterr().out
    assert f"discrepancies: {count}" in out
    assert _severity_line(severity, kind).search(out), out
    assert ("verdict: PASS" in out) == (exit_code == 0)


def test_low_issues_still_fail_with_fail_on_discrepancy(tmp_path):
    with live_apis(tmp_path, defects=["brand_mismatch"]) as config:
        assert _compare(config, "--fail-on") == 0
        assert _compare(config, "--fail-on-discrepancy") == 3
        assert _compare(config, "--fail-on", "low") == 3


# --- transport scenarios ---------------------------------------------------

@pytest.mark.parametrize("status", [503, 500, 429])
def test_recovers_from_temporary_outages(status, tmp_path, capsys):
    faults = FaultConfig(fail_first_n=2, fail_status=status)
    with live_apis(tmp_path, defects=["price_mismatch"], source_faults=faults,
                   destination_faults=faults) as config:
        assert _compare(config, "--fail-on") == 3  # 3 = finished and found the defect
    assert "discrepancies: 1" in capsys.readouterr().out


def test_gives_up_cleanly_when_outage_lasts(tmp_path, capsys):
    faults = FaultConfig(fail_first_n=100, fail_status=503)
    with live_apis(tmp_path, destination_faults=faults) as config:
        assert _compare(config, "--fail-on") == 1
    assert "marketplace" in capsys.readouterr().err


def test_slow_api_times_out_cleanly(tmp_path, capsys):
    slow = FaultConfig(delay_seconds=1.0)
    with live_apis(tmp_path, destination_faults=slow, timeout=0.2,
                   retry={"max_attempts": 2, "backoff_seconds": 0.01}) as config:
        assert _compare(config) == 1
    assert "marketplace" in capsys.readouterr().err


def test_unreachable_api(tmp_path, capsys):
    source = create_source_app(KEY)
    with serve_in_background(source) as source_url:
        config = _write_config(tmp_path, source_url, f"http://127.0.0.1:{free_port()}",
                               retry={"max_attempts": 1})
        assert _compare(config) == 1
    assert "marketplace" in capsys.readouterr().err


def test_wrong_credentials_fail_without_leaking(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("DESTINATION_API_TOKEN", "wrong-token-value-123")
    with live_apis(tmp_path) as config:
        assert _compare(config) == 1
    captured = capsys.readouterr()
    output = captured.out + captured.err
    assert "401" in output
    assert "wrong-token-value-123" not in output and TOKEN not in output


def test_missing_credentials(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("SOURCE_API_KEY")
    with live_apis(tmp_path) as config:
        assert _compare(config) == 1
    assert "SOURCE_API_KEY" in capsys.readouterr().err


# --- the data QA suite (datasentinel qa) ------------------------------------

def _junit(path: Path) -> tuple[ET.Element, dict[str, ET.Element]]:
    root = ET.parse(path).getroot()  # noqa: S314 - XML our own test run just wrote
    suite = root if root.tag == "testsuite" else root.find("testsuite")
    assert suite is not None
    return suite, {case.get("name"): case for case in suite.iter("testcase")}


def test_qa_on_buggy_sync(tmp_path, capsys):
    junit = tmp_path / "out" / "qa.xml"
    with live_apis(tmp_path) as config:
        assert main(["qa", "--config", str(config), "--junit", str(junit)]) == 3
    out = capsys.readouterr().out
    assert "DataSentinel QA verdict: FAIL (8 issue(s) at or above 'high')" in out

    suite, cases = _junit(junit)
    assert (suite.get("tests"), suite.get("failures")) == ("17", "8")
    failed = {name for name, case in cases.items() if case.find("failure") is not None}
    assert failed == {"test_quality_gate"} | {
        f"test_product[SKU-{n}]" for n in (1001, 1002, 1003, 1004, 1008, 1010, 1011)}
    message = cases["test_product[SKU-1002]"].find("failure").get("message")
    assert "CRITICAL value_mismatch: price: source=89.5 destination=98.50" in message
    issues = [p.get("value") for p in suite.iter("property") if p.get("name") == "issue"]
    assert len(issues) == 13  # passing products keep their low/medium issues too

    reports = list((tmp_path / "reports").glob("comparison-*.json"))
    assert len(reports) == 1
    for text in (junit.read_text(encoding="utf-8"), reports[0].read_text(encoding="utf-8")):
        assert KEY not in text and TOKEN not in text
    assert json.loads(reports[0].read_text(encoding="utf-8"))["quality_gate"]["verdict"] == "FAIL"


def test_qa_on_clean_sync(tmp_path):
    junit = tmp_path / "qa.xml"
    with live_apis(tmp_path, defects=[]) as config:
        assert main(["qa", "--config", str(config), "--junit", str(junit)]) == 0
    suite, _ = _junit(junit)
    assert (suite.get("tests"), suite.get("failures")) == ("16", "0")


def test_qa_fail_on_override(tmp_path):
    with live_apis(tmp_path, defects=["category_mismatch"]) as config:
        assert main(["qa", "--no-save", "--config", str(config)]) == 0
        assert main(["qa", "--no-save", "--config", str(config), "--fail-on", "medium"]) == 3
    assert not (tmp_path / "reports").exists()


def test_qa_passes_extra_pytest_arguments(tmp_path):
    junit = tmp_path / "qa.xml"
    with live_apis(tmp_path) as config:
        code = main(["qa", "--config", str(config), "--junit", str(junit),
                     "--", "-k", "SKU-1007"])
    assert code == 0
    suite, cases = _junit(junit)
    assert list(cases) == ["test_product[SKU-1007]"]


def test_qa_reports_a_broken_run_as_error(tmp_path, capsys):
    source = create_source_app(KEY)
    with serve_in_background(source) as source_url:
        config = _write_config(tmp_path, source_url, f"http://127.0.0.1:{free_port()}",
                               retry={"max_attempts": 1})
        assert main(["qa", "--config", str(config)]) == 1
    assert not (tmp_path / "reports").exists()  # no misleading half reports


def test_suite_also_runs_with_plain_pytest(tmp_path):
    with live_apis(tmp_path, defects=["price_mismatch"]) as config:
        code = pytest.main([str(SUITE_DIR), "--ds-config", str(config), "-q",
                            "-p", "no:cacheprovider", "-W",
                            "ignore::pytest.PytestAssertRewriteWarning"])
    assert code == pytest.ExitCode.TESTS_FAILED
