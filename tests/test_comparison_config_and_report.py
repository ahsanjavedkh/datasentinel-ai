import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from datasentinel.config.loader import ConfigError, load_config
from datasentinel.reporting.qa_report import default_report_path, write_json_report

EXAMPLE = Path(__file__).parent.parent / "config" / "datasentinel.example.yaml"


def _with_comparison(tmp_path, comparison):
    data = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    data["comparison"] = comparison
    path = tmp_path / "cfg.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def test_example_comparison_defaults_are_exact():
    cfg = load_config(EXAMPLE).comparison
    assert cfg.decimal_tolerance == Decimal("0")
    assert cfg.compare_variants is True


def test_tolerance_parsed_as_decimal(tmp_path):
    cfg = load_config(_with_comparison(tmp_path, {"decimal_tolerance": 0.01})).comparison
    assert cfg.decimal_tolerance == Decimal("0.01")


@pytest.mark.parametrize(
    ("comparison", "match"),
    [
        ({"ignore_fields": ["colour"]}, "not mapped"),
        ({"case_insensitive_fields": ["nope"]}, "not mapped"),
        ({"decimal_tolerance": -1}, "decimal_tolerance"),
        ({"unknown_option": True}, "unknown_option"),
    ],
)
def test_invalid_comparison_settings(tmp_path, comparison, match):
    with pytest.raises(ConfigError, match=match):
        load_config(_with_comparison(tmp_path, comparison))


def test_variant_field_names_are_accepted(tmp_path):
    cfg = load_config(_with_comparison(tmp_path, {"ignore_fields": ["attributes"]}))
    assert cfg.comparison.ignore_fields == ("attributes",)


def test_default_report_path_is_timestamped(tmp_path):
    path = default_report_path(tmp_path, datetime(2026, 12, 8, 9, 30, 5, tzinfo=UTC))
    assert path == tmp_path / "comparison-20261208-093005.json"


def test_write_json_report_creates_folders(tmp_path):
    target = write_json_report({"a": 1}, tmp_path / "nested" / "r.json")
    assert json.loads(target.read_text(encoding="utf-8")) == {"a": 1}
