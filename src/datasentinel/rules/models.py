"""Result types of the rules engine: each discrepancy with its severity and why."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from datasentinel.comparison.models import Discrepancy
from datasentinel.core.enums import DiscrepancyType as T
from datasentinel.core.enums import Severity

DEFAULT_RULE = "default"

# Built-in severity per discrepancy type, used when no rule matches.
# Override per project with `rules.type_severity` in the YAML.
DEFAULT_TYPE_SEVERITY = MappingProxyType({
    T.MISSING_IN_DESTINATION: Severity.CRITICAL,   # product cannot be sold at all
    T.UNEXPECTED_IN_DESTINATION: Severity.MEDIUM,  # stray listing, may sell something unknown
    T.DUPLICATE_SKU: Severity.HIGH,                # two offers for one product
    T.SKU_FORMAT_MISMATCH: Severity.LOW,           # matches after clean-up; fix at source
    T.UNMAPPABLE_RECORD: Severity.HIGH,            # record cannot be checked at all
    T.VALUE_MISMATCH: Severity.MEDIUM,             # refined by field rules (price, stock...)
    T.NULL_VALUE: Severity.HIGH,
    T.MISSING_FIELD: Severity.HIGH,
    T.TYPE_MISMATCH: Severity.MEDIUM,              # value readable but contract broken
    T.INVALID_VALUE: Severity.HIGH,
    T.MISSING_VARIANT: Severity.HIGH,              # a size/colour cannot be bought
    T.UNEXPECTED_VARIANT: Severity.MEDIUM,
    T.VARIANT_STRUCTURE: Severity.HIGH,
})


@dataclass(frozen=True)
class ClassifiedDiscrepancy:
    discrepancy: Discrepancy
    severity: Severity
    rule: str = DEFAULT_RULE      # name of the rule that decided, or "default"
    reason: str | None = None     # the rule's business description
    suppressed: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            **self.discrepancy.to_dict(),
            "severity": self.severity.value,
            "rule": self.rule,
            "reason": self.reason,
            "suppressed": self.suppressed,
        }


@dataclass(frozen=True)
class RulesResult:
    items: tuple[ClassifiedDiscrepancy, ...]
    fail_on: Severity

    @property
    def active(self) -> tuple[ClassifiedDiscrepancy, ...]:
        """Discrepancies that count (not suppressed)."""
        return tuple(i for i in self.items if not i.suppressed)

    @property
    def suppressed(self) -> tuple[ClassifiedDiscrepancy, ...]:
        return tuple(i for i in self.items if i.suppressed)

    @property
    def blocking(self) -> tuple[ClassifiedDiscrepancy, ...]:
        """Active discrepancies at or above the fail_on threshold."""
        return tuple(i for i in self.active if i.severity.at_least(self.fail_on))

    @property
    def highest_severity(self) -> Severity | None:
        active = self.active
        return max((i.severity for i in active), key=lambda s: s.rank) if active else None

    @property
    def passed(self) -> bool:
        return not self.blocking

    @property
    def verdict(self) -> str:
        return "PASS" if self.passed else "FAIL"

    def counts_by_severity(self) -> dict[str, int]:
        """Active discrepancies per severity, every level listed, most severe first."""
        counts = Counter(i.severity for i in self.active)
        return {s.value: counts[s] for s in Severity}

    def summary(self) -> dict[str, Any]:
        highest = self.highest_severity
        return {
            "verdict": self.verdict,
            "fail_on": self.fail_on.value,
            "blocking": len(self.blocking),
            "highest_severity": highest.value if highest else None,
            "by_severity": self.counts_by_severity(),
            "suppressed": len(self.suppressed),
        }
