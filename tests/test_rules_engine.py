from decimal import Decimal

import pytest

from datasentinel.comparison import ComparisonResult, Discrepancy, Side
from datasentinel.config.models import RuleConfig, RulesConfig
from datasentinel.core.enums import DiscrepancyType as T
from datasentinel.core.enums import Severity as S
from datasentinel.rules import DEFAULT_TYPE_SEVERITY, RulesEngine, rule_matches


def disc(kind=T.VALUE_MISMATCH, sku="SKU-1", field="price", src=None, dst=None, variant=None):
    return Discrepancy(kind, sku, Side.BOTH, "detail", field=field, variant_sku=variant,
                       source_value=src, destination_value=dst)


def result(*discrepancies):
    return ComparisonResult("src", "dst", 1, 1, ("SKU-1",), (), (), tuple(discrepancies))


def rule(**kw):
    kw.setdefault("name", "r")
    kw.setdefault("severity", "critical")
    return RuleConfig(**kw)


# --- severity levels -------------------------------------------------------

def test_severity_order():
    assert [s.rank for s in S] == [4, 3, 2, 1, 0]
    assert S.CRITICAL.at_least(S.HIGH) and S.HIGH.at_least(S.HIGH)
    assert not S.LOW.at_least(S.MEDIUM)


def test_every_discrepancy_type_has_a_default_severity():
    assert set(DEFAULT_TYPE_SEVERITY) == set(T)


def test_defaults_used_when_no_rule_matches():
    engine = RulesEngine()
    for kind in T:
        item = engine.classify_one(disc(kind=kind, field=None))
        assert (item.severity, item.rule) == (DEFAULT_TYPE_SEVERITY[kind], "default")


def test_type_severity_override():
    engine = RulesEngine(RulesConfig(type_severity={"unexpected_in_destination": "critical"}))
    item = engine.classify_one(disc(kind=T.UNEXPECTED_IN_DESTINATION, field=None))
    assert item.severity is S.CRITICAL
    assert engine.classify_one(disc(kind=T.DUPLICATE_SKU)).severity is S.HIGH  # others kept


# --- matching --------------------------------------------------------------

def test_first_matching_rule_wins():
    cfg = RulesConfig(rules=(rule(name="a", fields=("price",), severity="low"),
                             rule(name="b", fields=("price",), severity="critical")))
    item = RulesEngine(cfg).classify_one(disc(src=Decimal(1), dst=Decimal(2)))
    assert (item.rule, item.severity) == ("a", S.LOW)


@pytest.mark.parametrize(
    ("conditions", "d", "expected"),
    [
        ({"types": ("value_mismatch",)}, disc(), True),
        ({"types": ("null_value",)}, disc(), False),
        ({"fields": ("price", "stock")}, disc(field="stock"), True),
        ({"fields": ("brand",)}, disc(), False),
        ({"fields": ("price",)}, disc(field=None), False),
        ({"skus": ("SKU-*",)}, disc(sku="SKU-42"), True),
        ({"skus": ("SKU-9*",)}, disc(sku="SKU-42"), False),
        ({"skus": ("sku-*",)}, disc(sku="SKU-42"), False),        # case-sensitive
        ({"skus": ("*",)}, disc(sku=None), False),                 # no SKU never matches
        ({"level": "variant"}, disc(variant="SKU-1-RED"), True),
        ({"level": "variant"}, disc(), False),
        ({"level": "product"}, disc(variant="SKU-1-RED"), False),
        ({}, disc(kind=T.MISSING_IN_DESTINATION, field=None), True),  # no conditions
    ],
)
def test_conditions(conditions, d, expected):
    assert rule_matches(rule(**conditions), d) is expected


@pytest.mark.parametrize(
    ("conditions", "src", "dst", "expected"),
    [
        ({"min_pct_diff": 5}, Decimal("100"), Decimal("105"), True),    # inclusive
        ({"min_pct_diff": 5}, Decimal("100"), Decimal("104.99"), False),
        ({"min_pct_diff": 5}, Decimal("100"), Decimal("90"), True),     # either direction
        ({"max_pct_diff": 5}, Decimal("100"), Decimal("105"), True),
        ({"max_pct_diff": 5}, Decimal("100"), Decimal("106"), False),
        ({"min_abs_diff": 1}, 10, 11, True),
        ({"max_abs_diff": "0.5"}, Decimal("10"), Decimal("10.60"), False),
        ({"min_pct_diff": 1, "max_pct_diff": 10}, 100, 95, True),
        ({"min_pct_diff": 50}, 0, 3, True),                          # from 0: infinite %
        ({"max_pct_diff": 50}, 0, 3, False),
        ({"became_zero": True}, 15, 0, True),
        ({"became_zero": True}, 0, 15, False),
        ({"became_zero": True}, 15, 1, False),
        ({"min_abs_diff": 0}, "abc", "abd", False),                  # text: never numeric
        ({"min_abs_diff": 0}, True, False, False),                   # booleans are not numbers
        ({"min_abs_diff": 0}, None, 5, False),
    ],
)
def test_numeric_conditions(conditions, src, dst, expected):
    assert rule_matches(rule(**conditions), disc(src=src, dst=dst)) is expected


def test_numeric_rule_ignores_other_discrepancy_types():
    r = rule(fields=("price",), min_pct_diff=0)
    assert not rule_matches(r, disc(kind=T.NULL_VALUE, src=Decimal(1), dst=None))


# --- results ---------------------------------------------------------------

def test_suppressed_issue_is_kept_but_not_counted():
    cfg = RulesConfig(rules=(RuleConfig(name="known", skus=("SKU-9",), suppress=True,
                                        description="accepted"),))
    res = RulesEngine(cfg).classify(result(
        disc(kind=T.UNEXPECTED_IN_DESTINATION, sku="SKU-9", field=None),
        disc(kind=T.SKU_FORMAT_MISMATCH, field="sku"),
    ))
    assert len(res.items) == 2 and len(res.active) == 1
    (accepted,) = res.suppressed
    assert accepted.severity is S.MEDIUM  # no severity given: type default kept for reference
    assert (accepted.rule, accepted.reason) == ("known", "accepted")
    assert res.counts_by_severity()["medium"] == 0


def test_verdict_and_summary():
    engine = RulesEngine(RulesConfig(fail_on="high"))
    failing = engine.classify(result(disc(kind=T.MISSING_IN_DESTINATION, field=None),
                                     disc(kind=T.SKU_FORMAT_MISMATCH, field="sku")))
    assert failing.verdict == "FAIL"
    assert failing.summary() == {
        "verdict": "FAIL", "fail_on": "high", "blocking": 1, "highest_severity": "critical",
        "by_severity": {"critical": 1, "high": 0, "medium": 0, "low": 1, "info": 0},
        "suppressed": 0,
    }
    passing = engine.classify(result(disc(kind=T.SKU_FORMAT_MISMATCH, field="sku")))
    assert (passing.verdict, passing.highest_severity) == ("PASS", S.LOW)


def test_empty_comparison_passes():
    res = RulesEngine().classify(result())
    assert res.passed and res.highest_severity is None
    assert res.summary()["highest_severity"] is None


def test_classification_keeps_every_discrepancy_in_order():
    ds = [disc(sku=f"SKU-{i}", src=i, dst=i + 1) for i in range(5)]
    res = RulesEngine().classify(result(*ds))
    assert [c.discrepancy for c in res.items] == ds


def test_to_dict_adds_severity_fields():
    cfg = RulesConfig(rules=(rule(name="p", fields=("price",), description="why"),))
    data = RulesEngine(cfg).classify_one(disc(src=Decimal("1.0"), dst=Decimal("2"))).to_dict()
    assert data["severity"] == "critical" and data["rule"] == "p" and data["reason"] == "why"
    assert data["suppressed"] is False and data["source_value"] == "1.0"
