"""Shared vocabulary used by the config, comparison and rules packages.

Kept in one dependency-free module so the YAML models can validate these
names without importing the engines (which would be a circular import).
"""

from __future__ import annotations

from enum import StrEnum


class DiscrepancyType(StrEnum):
    # product presence and identity
    MISSING_IN_DESTINATION = "missing_in_destination"
    UNEXPECTED_IN_DESTINATION = "unexpected_in_destination"
    DUPLICATE_SKU = "duplicate_sku"
    SKU_FORMAT_MISMATCH = "sku_format_mismatch"
    UNMAPPABLE_RECORD = "unmappable_record"
    # field values
    VALUE_MISMATCH = "value_mismatch"
    NULL_VALUE = "null_value"
    MISSING_FIELD = "missing_field"
    TYPE_MISMATCH = "type_mismatch"
    INVALID_VALUE = "invalid_value"
    # variants
    MISSING_VARIANT = "missing_variant"
    UNEXPECTED_VARIANT = "unexpected_variant"
    VARIANT_STRUCTURE = "variant_structure"


class Severity(StrEnum):
    """Business impact of a discrepancy, most severe first."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"

    @property
    def rank(self) -> int:
        """Higher is more severe: critical=4 ... info=0."""
        return len(_ORDER) - 1 - _ORDER.index(self)

    def at_least(self, other: Severity) -> bool:
        return self.rank >= other.rank


_ORDER = list(Severity)
