from pathlib import Path

import pytest
import yaml

from datasentinel.config.loader import ConfigError, load_config
from datasentinel.core.enums import Severity

EXAMPLE = Path(__file__).parent.parent / "config" / "datasentinel.example.yaml"


def _with_rules(tmp_path, rules):
    data = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    data["rules"] = rules
    path = tmp_path / "cfg.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def test_example_rules_load():
    rules = load_config(EXAMPLE).rules
    assert rules.fail_on is Severity.HIGH
    assert [r.name for r in rules.rules] == [
        "stock-dropped-to-zero", "price-off-over-5-percent", "price-small-drift",
        "stock-mismatch", "wrong-category", "brand-text-differs",
    ]


def test_rules_section_is_optional(tmp_path):
    data = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    del data["rules"]
    path = tmp_path / "cfg.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    rules = load_config(path).rules
    assert rules.rules == () and rules.fail_on is Severity.HIGH


def test_sku_and_variant_fields_are_valid_rule_fields(tmp_path):
    cfg = load_config(_with_rules(tmp_path, {"rules": [
        {"name": "a", "fields": ["sku", "attributes"], "severity": "info"}]}))
    assert cfg.rules.rules[0].fields == ("sku", "attributes")


@pytest.mark.parametrize(
    ("rules", "match"),
    [
        ({"rules": [{"name": "a"}]}, "needs a severity or suppress"),
        ({"rules": [{"name": "a", "severity": "urgent"}]}, "severity"),
        ({"rules": [{"name": "a", "severity": "low", "types": ["typo"]}]}, "types"),
        ({"rules": [{"name": "a", "severity": "low", "fields": ["colour"]}]}, "not mapped"),
        ({"rules": [{"name": "a", "severity": "low", "types": ["null_value"],
                     "min_pct_diff": 5}]}, "only apply to value_mismatch"),
        ({"rules": [{"name": "a", "severity": "low", "min_pct_diff": 10,
                     "max_pct_diff": 5}]}, "minimum is greater than maximum"),
        ({"rules": [{"name": "a", "severity": "low", "min_abs_diff": -1}]}, "min_abs_diff"),
        ({"rules": [{"name": "a", "severity": "low"},
                    {"name": "a", "severity": "high"}]}, "duplicate rule names"),
        ({"rules": [{"name": "", "severity": "low"}]}, "name"),
        ({"rules": [{"name": "a", "severity": "low", "level": "sku"}]}, "level"),
        ({"rules": [{"name": "a", "severity": "low", "colour": "red"}]}, "colour"),
        ({"fail_on": "panic"}, "fail_on"),
        ({"type_severity": {"not_a_type": "low"}}, "type_severity"),
    ],
)
def test_invalid_rules(tmp_path, rules, match):
    with pytest.raises(ConfigError, match=match):
        load_config(_with_rules(tmp_path, rules))
