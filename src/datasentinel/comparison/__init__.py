"""Deterministic comparison engine (Phase 5): canonical source vs destination."""

from datasentinel.comparison.engine import ComparisonEngine
from datasentinel.comparison.models import (
    ComparisonResult,
    Discrepancy,
    DiscrepancyType,
    Side,
)

__all__ = ["ComparisonEngine", "ComparisonResult", "Discrepancy", "DiscrepancyType", "Side"]
