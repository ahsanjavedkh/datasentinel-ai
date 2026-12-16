"""The full pipeline against the mock APIs must find every injected defect,
and nothing else: no misses and no false alarms."""

import json

import pytest
from fastapi.testclient import TestClient

from datasentinel.comparison import DiscrepancyType as T
from datasentinel.config.loader import load_config
from datasentinel.mock_apis.data import CLEAN_SKUS, SCENARIOS
from datasentinel.mock_apis.destination_api import create_destination_app
from datasentinel.mock_apis.source_api import create_source_app
from datasentinel.pipeline import PipelineError, run_pipeline
from datasentinel.reporting.qa_report import build_report, render_text

ENV = {"SOURCE_API_KEY": "gt-source", "DESTINATION_API_TOKEN": "gt-dest"}

# Each injected scenario and the discrepancy that must represent it.
EXPECTED = {
    ("SKU-1001", T.VALUE_MISMATCH, "SKU-1001-WHT.stock"),   # variant_stock_mismatch
    ("SKU-1002", T.VALUE_MISMATCH, "price"),                # price_mismatch
    ("SKU-1003", T.MISSING_VARIANT, "SKU-1003-44"),         # missing_variant
    ("SKU-1004", T.VALUE_MISMATCH, "stock"),                # stock_mismatch
    ("SKU-1005", T.VALUE_MISMATCH, "brand"),                # brand_mismatch
    ("SKU-1006", T.VALUE_MISMATCH, "category"),             # category_mismatch
    ("SKU-1008", T.NULL_VALUE, "price"),                    # null_value
    ("SKU-1009", T.TYPE_MISMATCH, "stock"),                 # type_mismatch
    ("SKU-1010", T.MISSING_IN_DESTINATION, "-"),            # missing_in_destination
    ("SKU-1011", T.DUPLICATE_SKU, "-"),                     # duplicate_sku
    ("SKU-1011", T.VALUE_MISMATCH, "price"),                # ...the duplicate's wrong price
    ("SKU-1012", T.SKU_FORMAT_MISMATCH, "sku"),             # sku_format_mismatch
    ("SKU-9999", T.UNEXPECTED_IN_DESTINATION, "-"),         # unexpected_in_destination
}


@pytest.fixture(scope="module")
def setup(tmp_path_factory):
    from pathlib import Path

    config = load_config(Path(__file__).parent.parent / "config" / "datasentinel.example.yaml")
    run = run_pipeline(
        config,
        env=ENV,
        source_client=TestClient(create_source_app(ENV["SOURCE_API_KEY"])),
        destination_client=TestClient(create_destination_app(ENV["DESTINATION_API_TOKEN"])),
    )
    return config, run


def test_finds_exactly_the_injected_defects(setup):
    _, run = setup
    found = {(d.sku, d.type, d.location) for d in run.comparison.discrepancies}
    assert found == EXPECTED
    assert len(run.comparison.discrepancies) == len(EXPECTED)  # no duplicates either


def test_every_scenario_is_covered(setup):
    _, run = setup
    skus_with_findings = {d.sku for d in run.comparison.discrepancies}
    assert {s.sku for s in SCENARIOS} == skus_with_findings


def test_clean_products(setup):
    _, run = setup
    assert run.comparison.clean_skus == CLEAN_SKUS


def test_summary_counts(setup):
    _, run = setup
    s = run.comparison.summary()
    assert (s["source_products"], s["destination_products"]) == (12, 13)
    assert (s["matched_skus"], s["missing_in_destination"],
            s["unexpected_in_destination"]) == (11, 1, 1)
    assert s["total_discrepancies"] == 13


def test_duplicate_copy_carries_its_record_index(setup):
    _, run = setup
    (mismatch,) = [d for d in run.comparison.discrepancies
                   if d.sku == "SKU-1011" and d.type is T.VALUE_MISMATCH]
    assert str(mismatch.destination_value) == "12.00"
    assert mismatch.destination_index == 11


def test_report_is_json_and_secret_free(setup):
    config, run = setup
    report = build_report(config, run)
    text = json.dumps(report)
    for secret in ENV.values():
        assert secret not in text
    assert report["summary"]["total_discrepancies"] == 13
    assert report["source"]["url"] == "http://127.0.0.1:8001/products"
    assert report["destination"]["pages"] == 4


def test_text_report(setup):
    config, run = setup
    text = render_text(build_report(config, run))
    assert "discrepancies: 13" in text
    assert "price: source=89.5 destination=98.50" in text
    assert "Clean (identical on both sides): SKU-1007" in text


def test_pipeline_requires_mapping(setup):
    config, _ = setup
    with pytest.raises(PipelineError):
        run_pipeline(config.model_copy(update={"mapping": None}), env=ENV)
