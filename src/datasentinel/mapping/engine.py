"""Field mapping engine: raw API records -> canonical products.

One FieldMapper is built per side from its SideMapping config. It is pure
and deterministic: no network, no AI, no de-duplication, no guessing.
Records without a usable SKU are reported as unmappable, never dropped silently.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from datasentinel.config.models import FieldSpec, KeySpec, SideMapping
from datasentinel.core.json_path import get_path
from datasentinel.core.logging import get_logger
from datasentinel.mapping.models import (
    CanonicalProduct,
    CanonicalVariant,
    FieldValue,
    MappingResult,
    UnmappableRecord,
)
from datasentinel.mapping.transforms import build_pipeline
from datasentinel.mapping.types import FieldStatus, convert, json_type_name

_ABSENT = object()
log = get_logger("mapping")


class _CompiledField:
    def __init__(self, spec: FieldSpec) -> None:
        self.spec = spec
        self.transform = build_pipeline(spec.transforms)

    def read(self, record: dict[str, Any]) -> FieldValue | None:
        """Return the FieldValue, or None for an absent optional field."""
        raw = get_path(record, self.spec.path, default=_ABSENT)
        if raw is _ABSENT:
            if not self.spec.required:
                return None
            return FieldValue(None, None, FieldStatus.MISSING, f"'{self.spec.path}' not found")

        result = convert(raw, self.spec.type, self.spec.expected_raw_type)
        value = result.value
        if isinstance(value, str):
            value = self.transform(value)
        return FieldValue(raw, value, result.status, result.message)


class _CompiledKey:
    def __init__(self, spec: KeySpec) -> None:
        self.spec = spec
        self.transform = build_pipeline(spec.transforms)

    def read(self, record: dict[str, Any]) -> tuple[str | None, Any, FieldStatus, str | None]:
        """Return (normalised sku, raw sku, status, problem). sku is None if unusable."""
        raw = get_path(record, self.spec.path, default=_ABSENT)
        if raw is _ABSENT:
            return None, None, FieldStatus.MISSING, f"match key '{self.spec.path}' not found"
        if raw is None:
            return None, None, FieldStatus.NULL, f"match key '{self.spec.path}' is null"

        status = FieldStatus.OK
        if isinstance(raw, str):
            text = raw
        elif isinstance(raw, int) and not isinstance(raw, bool):
            text, status = str(raw), FieldStatus.TYPE_MISMATCH  # numeric SKU: matchable, flagged
        else:
            return None, raw, FieldStatus.TYPE_MISMATCH, (
                f"match key '{self.spec.path}' is {json_type_name(raw)}, not a string"
            )

        sku = self.transform(text)
        if not sku:
            return None, raw, FieldStatus.INVALID, f"match key '{self.spec.path}' is empty"
        return sku, raw, status, None


def _read_fields(
    compiled: dict[str, _CompiledField], record: dict[str, Any]
) -> dict[str, FieldValue]:
    out: dict[str, FieldValue] = {}
    for name, field in compiled.items():
        value = field.read(record)
        if value is not None:
            out[name] = value
    return out


class FieldMapper:
    """Maps the raw records of one API onto the canonical product model."""

    def __init__(self, mapping: SideMapping) -> None:
        self._key = _CompiledKey(mapping.match_key)
        self._fields = {n: _CompiledField(s) for n, s in mapping.fields.items()}
        self._variants = mapping.variants
        if mapping.variants:
            self._variant_key = _CompiledKey(mapping.variants.match_key)
            self._variant_fields = {
                n: _CompiledField(s) for n, s in mapping.variants.fields.items()
            }

    def map_records(self, api_name: str, records: Iterable[dict[str, Any]]) -> MappingResult:
        result = MappingResult(api_name)
        for index, record in enumerate(records):
            if not isinstance(record, dict):
                result.unmappable.append(
                    UnmappableRecord(api_name, index, f"record is {json_type_name(record)}")
                )
                continue
            sku, raw_sku, key_status, problem = self._key.read(record)
            if sku is None:
                result.unmappable.append(UnmappableRecord(api_name, index, problem or "no key"))
                continue

            variants, variants_status, variant_issues = self._map_variants(record)
            result.products.append(
                CanonicalProduct(
                    api_name=api_name,
                    index=index,
                    sku=sku,
                    raw_sku=raw_sku,
                    key_status=key_status,
                    fields=_read_fields(self._fields, record),
                    variants=variants,
                    variants_status=variants_status,
                    variant_issues=variant_issues,
                )
            )

        log.info(
            "Mapped %d products from %s (%d unmappable)",
            len(result.products), api_name, len(result.unmappable),
        )
        return result

    def _map_variants(
        self, record: dict[str, Any]
    ) -> tuple[tuple[CanonicalVariant, ...], FieldStatus, tuple[str, ...]]:
        if self._variants is None:
            return (), FieldStatus.OK, ()

        raw_list = get_path(record, self._variants.path, default=_ABSENT)
        if raw_list is _ABSENT:
            return (), FieldStatus.MISSING, (f"'{self._variants.path}' not found",)
        if raw_list is None:
            return (), FieldStatus.NULL, (f"'{self._variants.path}' is null",)
        if not isinstance(raw_list, list):
            return (), FieldStatus.TYPE_MISMATCH, (
                f"'{self._variants.path}' is {json_type_name(raw_list)}, not a list",
            )

        variants: list[CanonicalVariant] = []
        issues: list[str] = []
        for position, raw_variant in enumerate(raw_list):
            if not isinstance(raw_variant, dict):
                issues.append(f"variant {position} is {json_type_name(raw_variant)}")
                continue
            sku, raw_sku, _, problem = self._variant_key.read(raw_variant)
            if sku is None:
                issues.append(f"variant {position}: {problem}")
                continue
            variants.append(
                CanonicalVariant(sku, raw_sku, _read_fields(self._variant_fields, raw_variant))
            )
        return tuple(variants), FieldStatus.OK, tuple(issues)
