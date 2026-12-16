"""Deterministic comparison engine: canonical source vs canonical destination.

Pure Python rules, no AI. Three passes:
  1. identity   - unmappable records, duplicate SKUs, SKU format problems
  2. quality    - every field whose mapping status is not ok (null, missing,
                  wrong type, invalid), on each side, products and variants
  3. matching   - pair products by SKU; report missing / unexpected products,
                  then compare values field by field and variant by variant

A destination SKU that appears more than once is compared against the source
once per copy, so a corrupted duplicate is reported with its own record index.
"""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal
from typing import Any

from datasentinel.comparison.models import (
    ComparisonResult,
    Discrepancy,
    DiscrepancyType,
    Side,
)
from datasentinel.config.models import ComparisonConfig
from datasentinel.core.logging import get_logger
from datasentinel.mapping.models import CanonicalProduct, FieldValue, MappingResult
from datasentinel.mapping.types import FieldStatus

log = get_logger("comparison")
T = DiscrepancyType

_STATUS_TO_TYPE = {
    FieldStatus.NULL: T.NULL_VALUE,
    FieldStatus.MISSING: T.MISSING_FIELD,
    FieldStatus.TYPE_MISMATCH: T.TYPE_MISMATCH,
    FieldStatus.INVALID: T.INVALID_VALUE,
}
_COMPARABLE = (FieldStatus.OK, FieldStatus.TYPE_MISMATCH)


def _group(products: Iterable[CanonicalProduct]) -> dict[str, list[CanonicalProduct]]:
    groups: dict[str, list[CanonicalProduct]] = {}
    for product in products:
        groups.setdefault(product.sku, []).append(product)
    return groups


def _index_kwargs(side: Side, index: int) -> dict[str, int]:
    return {"source_index": index} if side is Side.SOURCE else {"destination_index": index}


def _value_kwargs(side: Side, value: Any) -> dict[str, Any]:
    return {"source_value": value} if side is Side.SOURCE else {"destination_value": value}


class ComparisonEngine:
    def __init__(self, settings: ComparisonConfig | None = None) -> None:
        self._cfg = settings or ComparisonConfig()
        self._ignored = set(self._cfg.ignore_fields)
        self._case_insensitive = set(self._cfg.case_insensitive_fields)

    # -- public ------------------------------------------------------------
    def compare(self, source: MappingResult, destination: MappingResult) -> ComparisonResult:
        found: list[Discrepancy] = []
        src = _group(source.products)
        dst = _group(destination.products)

        for side, result, groups in ((Side.SOURCE, source, src),
                                     (Side.DESTINATION, destination, dst)):
            found += self._identity_issues(side, result, groups)
            for product in result.products:
                found += self._quality_issues(side, product)

        matched, missing, unexpected = [], [], []
        for sku in list(src) + [s for s in dst if s not in src]:
            if sku in src and sku not in dst:
                missing.append(sku)
                p = src[sku][0]
                found.append(Discrepancy(
                    T.MISSING_IN_DESTINATION, sku, Side.SOURCE,
                    f"'{sku}' exists in {source.api_name} but not in {destination.api_name}",
                    source_index=p.index,
                ))
            elif sku in dst and sku not in src:
                unexpected.append(sku)
                p = dst[sku][0]
                found.append(Discrepancy(
                    T.UNEXPECTED_IN_DESTINATION, sku, Side.DESTINATION,
                    f"'{sku}' exists in {destination.api_name} but not in {source.api_name}",
                    destination_index=p.index,
                ))
            else:
                matched.append(sku)
                for dst_copy in dst[sku]:
                    found += self._compare_pair(src[sku][0], dst_copy)

        order: dict[str, int] = {}
        for sku in list(src) + list(dst):  # source order first, then destination-only SKUs
            order.setdefault(sku, len(order))
        found.sort(key=lambda d: order.get(d.sku or "", len(order)))  # stable: keeps pass order

        result = ComparisonResult(
            source_name=source.api_name,
            destination_name=destination.api_name,
            source_products=len(source.products),
            destination_products=len(destination.products),
            matched_skus=tuple(matched),
            missing_in_destination=tuple(missing),
            unexpected_in_destination=tuple(unexpected),
            discrepancies=tuple(found),
        )
        log.info("Compared %d matched SKUs: %d discrepancies", len(matched), len(found))
        return result

    # -- pass 1: identity --------------------------------------------------
    def _identity_issues(
        self, side: Side, result: MappingResult, groups: dict[str, list[CanonicalProduct]]
    ) -> list[Discrepancy]:
        out = [
            Discrepancy(T.UNMAPPABLE_RECORD, None, side,
                        f"record #{u.index} in {u.api_name} has no usable SKU: {u.reason}",
                        **_index_kwargs(side, u.index))
            for u in result.unmappable
        ]
        for sku, copies in groups.items():
            if len(copies) > 1:
                positions = ", ".join(f"#{p.index}" for p in copies)
                out.append(Discrepancy(
                    T.DUPLICATE_SKU, sku, side,
                    f"'{sku}' appears {len(copies)} times in {result.api_name} "
                    f"(records {positions})",
                    **_index_kwargs(side, copies[1].index),
                ))
            for p in copies:
                if p.sku_was_normalised or p.key_status is not FieldStatus.OK:
                    out.append(Discrepancy(
                        T.SKU_FORMAT_MISMATCH, sku, side,
                        f"SKU sent as {p.raw_sku!r}, matched as {sku!r}",
                        field="sku", **_value_kwargs(side, p.raw_sku),
                        **_index_kwargs(side, p.index),
                    ))
        return out

    # -- pass 2: data quality on each side ---------------------------------
    def _quality_issues(self, side: Side, product: CanonicalProduct) -> list[Discrepancy]:
        out = self._field_status_issues(side, product, product.fields, variant_sku=None)
        if product.variants_status is not FieldStatus.OK or product.variant_issues:
            problems = list(product.variant_issues) or [product.variants_status.value]
            for problem in problems:
                out.append(Discrepancy(T.VARIANT_STRUCTURE, product.sku, side,
                                       f"variants: {problem}", field="variants",
                                       **_index_kwargs(side, product.index)))
        for variant in product.variants:
            out += self._field_status_issues(side, product, variant.fields, variant.sku)
        return out

    def _field_status_issues(
        self, side: Side, product: CanonicalProduct,
        fields: dict[str, FieldValue], variant_sku: str | None,
    ) -> list[Discrepancy]:
        out = []
        for name, fv in fields.items():
            if name in self._ignored or fv.status not in _STATUS_TO_TYPE:
                continue
            out.append(Discrepancy(
                _STATUS_TO_TYPE[fv.status], product.sku, side,
                f"{side.value} {variant_sku + '.' if variant_sku else ''}{name}: {fv.message}",
                field=name, variant_sku=variant_sku,
                **_value_kwargs(side, fv.raw), **_index_kwargs(side, product.index),
            ))
        return out

    # -- pass 3: value comparison ------------------------------------------
    def _compare_pair(self, s: CanonicalProduct, d: CanonicalProduct) -> list[Discrepancy]:
        out = self._compare_fields(s, d, s.fields, d.fields, variant_sku=None)
        if not self._cfg.compare_variants:
            return out
        if s.variants_status is not FieldStatus.OK or d.variants_status is not FieldStatus.OK:
            return out  # already reported as variant_structure

        s_variants = {v.sku: v for v in s.variants}
        d_variants = {v.sku: v for v in d.variants}
        for sku, sv in s_variants.items():
            dv = d_variants.get(sku)
            if dv is None:
                out.append(Discrepancy(
                    T.MISSING_VARIANT, s.sku, Side.SOURCE,
                    f"variant '{sku}' of {s.sku} is missing in destination",
                    variant_sku=sku, source_index=s.index, destination_index=d.index,
                ))
            else:
                out += self._compare_fields(s, d, sv.fields, dv.fields, variant_sku=sku)
        for sku in d_variants:
            if sku not in s_variants:
                out.append(Discrepancy(
                    T.UNEXPECTED_VARIANT, s.sku, Side.DESTINATION,
                    f"variant '{sku}' of {s.sku} exists only in destination",
                    variant_sku=sku, source_index=s.index, destination_index=d.index,
                ))
        return out

    def _compare_fields(
        self, s: CanonicalProduct, d: CanonicalProduct,
        s_fields: dict[str, FieldValue], d_fields: dict[str, FieldValue],
        variant_sku: str | None,
    ) -> list[Discrepancy]:
        out = []
        for name, sv in s_fields.items():
            dv = d_fields.get(name)
            if name in self._ignored or dv is None:
                continue
            if sv.status not in _COMPARABLE or dv.status not in _COMPARABLE:
                continue  # null / missing / invalid: already reported in pass 2
            if sv.value is None or dv.value is None:
                continue
            if self._equal(name, sv.value, dv.value):
                continue
            where = f"{variant_sku}.{name}" if variant_sku else name
            out.append(Discrepancy(
                T.VALUE_MISMATCH, s.sku, Side.BOTH,
                f"{where}: source={_show(sv.value)} destination={_show(dv.value)}",
                field=name, variant_sku=variant_sku,
                source_value=sv.value, destination_value=dv.value,
                source_index=s.index, destination_index=d.index,
            ))
        return out

    def _equal(self, field: str, a: Any, b: Any) -> bool:
        if isinstance(a, Decimal) or isinstance(b, Decimal):
            try:
                return abs(Decimal(str(a)) - Decimal(str(b))) <= self._cfg.decimal_tolerance
            except ArithmeticError:
                return False
        if isinstance(a, str) and isinstance(b, str) and field in self._case_insensitive:
            return a.casefold() == b.casefold()
        return a == b


def _show(value: Any) -> str:
    return repr(value) if isinstance(value, str) else str(value)

