"""Business rules and severity classification (Phase 6)."""

from datasentinel.core.enums import Severity
from datasentinel.rules.engine import RulesEngine, rule_matches
from datasentinel.rules.models import (
    DEFAULT_TYPE_SEVERITY,
    ClassifiedDiscrepancy,
    RulesResult,
)

__all__ = [
    "DEFAULT_TYPE_SEVERITY",
    "ClassifiedDiscrepancy",
    "RulesEngine",
    "RulesResult",
    "Severity",
    "rule_matches",
]
