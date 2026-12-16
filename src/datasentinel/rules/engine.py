"""Assigns a business severity to every discrepancy found by the comparison engine.

Deterministic: the same discrepancies and rules always give the same result.
For each discrepancy the rules are checked in the order written in the YAML and
the first rule whose conditions all hold decides. If none matches, the severity
comes from `rules.type_severity`, then from the built-in DEFAULT_TYPE_SEVERITY.
The rules engine never adds, removes or changes discrepancies; it only labels them.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from fnmatch import fnmatchcase

from datasentinel.comparison.models import ComparisonResult, Discrepancy
from datasentinel.config.models import RuleConfig, RulesConfig
from datasentinel.core.enums import DiscrepancyType, Severity
from datasentinel.rules.models import (
    DEFAULT_RULE,
    DEFAULT_TYPE_SEVERITY,
    ClassifiedDiscrepancy,
    RulesResult,
)

_INFINITE = Decimal("Infinity")


def _number(value: object) -> Decimal | None:
    """Decimal for int/Decimal/float values; None for anything else (bool included)."""
    if isinstance(value, bool) or not isinstance(value, int | float | Decimal):
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def _differences(d: Discrepancy) -> tuple[Decimal, Decimal, Decimal, Decimal] | None:
    """(source, destination, absolute difference, percent of source) for numeric mismatches."""
    if d.type is not DiscrepancyType.VALUE_MISMATCH:
        return None
    src, dst = _number(d.source_value), _number(d.destination_value)
    if src is None or dst is None:
        return None
    diff = abs(dst - src)
    if src == 0:
        pct = Decimal(0) if diff == 0 else _INFINITE
    else:
        pct = diff / abs(src) * 100
    return src, dst, diff, pct


def _within(value: Decimal, low: Decimal | None, high: Decimal | None) -> bool:
    return (low is None or value >= low) and (high is None or value <= high)


def rule_matches(rule: RuleConfig, d: Discrepancy) -> bool:
    if rule.types and d.type not in rule.types:
        return False
    if rule.fields and d.field not in rule.fields:
        return False
    if rule.skus and not (d.sku and any(fnmatchcase(d.sku, p) for p in rule.skus)):
        return False
    if rule.level == "variant" and d.variant_sku is None:
        return False
    if rule.level == "product" and d.variant_sku is not None:
        return False
    if rule.is_numeric:
        numbers = _differences(d)
        if numbers is None:
            return False
        src, dst, diff, pct = numbers
        if rule.became_zero and not (src > 0 and dst == 0):
            return False
        if not _within(diff, rule.min_abs_diff, rule.max_abs_diff):
            return False
        if not _within(pct, rule.min_pct_diff, rule.max_pct_diff):
            return False
    return True


class RulesEngine:
    def __init__(self, config: RulesConfig | None = None) -> None:
        self._config = config or RulesConfig()
        self._type_severity = {**DEFAULT_TYPE_SEVERITY, **self._config.type_severity}

    def default_severity(self, kind: DiscrepancyType) -> Severity:
        return self._type_severity[kind]

    def classify_one(self, d: Discrepancy) -> ClassifiedDiscrepancy:
        for rule in self._config.rules:
            if rule_matches(rule, d):
                return ClassifiedDiscrepancy(
                    discrepancy=d,
                    severity=rule.severity or self.default_severity(d.type),
                    rule=rule.name,
                    reason=rule.description,
                    suppressed=rule.suppress,
                )
        return ClassifiedDiscrepancy(d, self.default_severity(d.type), DEFAULT_RULE)

    def classify(self, comparison: ComparisonResult) -> RulesResult:
        items = tuple(self.classify_one(d) for d in comparison.discrepancies)
        return RulesResult(items=items, fail_on=self._config.fail_on)
