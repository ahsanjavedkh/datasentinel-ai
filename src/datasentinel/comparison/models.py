"""Result types of the comparison engine: one Discrepancy per detected problem."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from datasentinel.core.enums import DiscrepancyType
from datasentinel.mapping.models import to_jsonable

__all__ = ["ComparisonResult", "Discrepancy", "DiscrepancyType", "Side"]


class Side(StrEnum):
    SOURCE = "source"
    DESTINATION = "destination"
    BOTH = "both"


@dataclass(frozen=True)
class Discrepancy:
    type: DiscrepancyType
    sku: str | None
    side: Side
    detail: str
    field: str | None = None
    variant_sku: str | None = None
    source_value: Any = None
    destination_value: Any = None
    source_index: int | None = None       # record position in the source response
    destination_index: int | None = None  # record position in the destination response

    @property
    def location(self) -> str:
        """Human-readable 'where': field, or variant.field."""
        parts = [p for p in (self.variant_sku, self.field) if p]
        return ".".join(parts) if parts else "-"

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type.value,
            "sku": self.sku,
            "side": self.side.value,
            "field": self.field,
            "variant_sku": self.variant_sku,
            "source_value": to_jsonable(self.source_value),
            "destination_value": to_jsonable(self.destination_value),
            "source_index": self.source_index,
            "destination_index": self.destination_index,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class ComparisonResult:
    source_name: str
    destination_name: str
    source_products: int
    destination_products: int
    matched_skus: tuple[str, ...]
    missing_in_destination: tuple[str, ...]
    unexpected_in_destination: tuple[str, ...]
    discrepancies: tuple[Discrepancy, ...] = field(default_factory=tuple)

    @property
    def skus_with_issues(self) -> set[str]:
        return {d.sku for d in self.discrepancies if d.sku}

    @property
    def clean_skus(self) -> tuple[str, ...]:
        """Matched SKUs with no discrepancy of any kind."""
        issues = self.skus_with_issues
        return tuple(s for s in self.matched_skus if s not in issues)

    def counts_by_type(self) -> dict[str, int]:
        counts = Counter(d.type.value for d in self.discrepancies)
        return {t.value: counts[t.value] for t in DiscrepancyType if counts[t.value]}

    def summary(self) -> dict[str, Any]:
        return {
            "source_products": self.source_products,
            "destination_products": self.destination_products,
            "matched_skus": len(self.matched_skus),
            "clean_skus": len(self.clean_skus),
            "skus_with_issues": len(self.skus_with_issues),
            "missing_in_destination": len(self.missing_in_destination),
            "unexpected_in_destination": len(self.unexpected_in_destination),
            "total_discrepancies": len(self.discrepancies),
            "by_type": self.counts_by_type(),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source_name,
            "destination": self.destination_name,
            "summary": self.summary(),
            "discrepancies": [d.to_dict() for d in self.discrepancies],
        }
