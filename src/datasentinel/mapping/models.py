"""The canonical product model produced by the mapping engine.

Every field keeps its raw value, the converted value and a status, so the
comparison engine (Phase 5) can report nulls, type mismatches and format
differences instead of having them silently normalised away.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from datasentinel.mapping.types import FieldStatus


def _jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_jsonable(v) for v in value]
    return value


to_jsonable = _jsonable  # public name for other packages (comparison, reporting)


@dataclass(frozen=True)
class FieldValue:
    raw: Any
    value: Any
    status: FieldStatus
    message: str | None = None

    @property
    def ok(self) -> bool:
        return self.status is FieldStatus.OK

    def to_dict(self) -> dict[str, Any]:
        out = {"value": _jsonable(self.value), "status": self.status.value}
        if not self.ok:
            out["raw"] = _jsonable(self.raw)
            out["message"] = self.message
        return out


@dataclass(frozen=True)
class CanonicalVariant:
    sku: str
    raw_sku: Any
    fields: dict[str, FieldValue]

    def to_dict(self) -> dict[str, Any]:
        return {
            "sku": self.sku,
            "raw_sku": self.raw_sku,
            "fields": {k: v.to_dict() for k, v in self.fields.items()},
        }


@dataclass(frozen=True)
class CanonicalProduct:
    api_name: str
    index: int              # position in the API response (duplicates keep their own index)
    sku: str                # normalised match key
    raw_sku: Any            # exactly as the API sent it
    key_status: FieldStatus
    fields: dict[str, FieldValue]
    variants: tuple[CanonicalVariant, ...] = ()
    variants_status: FieldStatus = FieldStatus.OK
    variant_issues: tuple[str, ...] = ()

    @property
    def sku_was_normalised(self) -> bool:
        return self.raw_sku != self.sku

    def field_issues(self) -> list[tuple[str, FieldValue]]:
        """(name, value) for every product-level field whose status is not OK."""
        return [(name, fv) for name, fv in self.fields.items() if not fv.ok]

    def to_dict(self) -> dict[str, Any]:
        return {
            "api_name": self.api_name,
            "index": self.index,
            "sku": self.sku,
            "raw_sku": self.raw_sku,
            "key_status": self.key_status.value,
            "fields": {k: v.to_dict() for k, v in self.fields.items()},
            "variants": [v.to_dict() for v in self.variants],
            "variants_status": self.variants_status.value,
            "variant_issues": list(self.variant_issues),
        }


@dataclass(frozen=True)
class UnmappableRecord:
    """A record that could not be matched at all (no usable SKU)."""

    api_name: str
    index: int
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {"api_name": self.api_name, "index": self.index, "reason": self.reason}


@dataclass(frozen=True)
class MappingResult:
    api_name: str
    products: list[CanonicalProduct] = field(default_factory=list)
    unmappable: list[UnmappableRecord] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "api_name": self.api_name,
            "products": [p.to_dict() for p in self.products],
            "unmappable": [u.to_dict() for u in self.unmappable],
        }
