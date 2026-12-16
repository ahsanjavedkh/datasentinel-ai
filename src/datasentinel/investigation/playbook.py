"""Built-in playbook: deterministic, offline explanations for each kind of finding.

Used when no Claude API key is configured, and as the fallback whenever a Claude
call fails. It knows the usual causes of each discrepancy type in marketplace
integrations; it cannot see beyond the data, so its confidence is "low".
"""

from __future__ import annotations

from typing import Literal

from datasentinel.core.enums import DiscrepancyType as T
from datasentinel.investigation.models import Explanation, ProductCase
from datasentinel.rules import ClassifiedDiscrepancy

# type -> (likely cause, suggested fix, check)
_PLAYBOOK: dict[T, tuple[str, str, str]] = {
    T.MISSING_IN_DESTINATION: (
        "The product was never created on the marketplace, or it was rejected or "
        "unlisted there (validation error, missing mandatory attribute, blocked category).",
        "Re-run the product export for this SKU and read the marketplace's import "
        "or rejection log.",
        "Search the marketplace back office for the SKU, including inactive listings.",
    ),
    T.UNEXPECTED_IN_DESTINATION: (
        "The listing exists only on the marketplace: created there by hand, left over "
        "after the product was deleted at the source, or created under another SKU.",
        "Decide whether it should exist; if not, delist it, otherwise add it to the "
        "source or accept it with a suppress rule.",
        "Check who created the listing and when.",
    ),
    T.DUPLICATE_SKU: (
        "The sync created the product twice, typically after a retry or timeout where "
        "the first create had actually succeeded.",
        "Remove the extra listing and make the create step idempotent (look up by SKU "
        "before creating).",
        "Compare the creation timestamps of both listings with the sync job logs.",
    ),
    T.SKU_FORMAT_MISMATCH: (
        "The SKU is stored with extra whitespace or different letter case at one side, "
        "usually from manual entry or a spreadsheet import.",
        "Clean the SKU in the system that sent it and trim SKUs in the export.",
        "Look at the raw SKU value in the API response.",
    ),
    T.UNMAPPABLE_RECORD: (
        "The record has no usable SKU, so it cannot be matched or checked at all.",
        "Fix or remove the record in the system that sent it.",
        "Open the record at the reported position in the API response.",
    ),
    T.VALUE_MISMATCH: (
        "The field was changed on one side and the update did not reach the other, "
        "or the value was transformed incorrectly during the sync.",
        "Correct the value at the destination and re-sync the product.",
        "Compare the last-modified dates of the product on both sides.",
    ),
    T.NULL_VALUE: (
        "The field is empty: the value was missing when the product was exported, or the "
        "sync's field mapping wrote null.",
        "Fill the field and re-sync; make the export reject records without it.",
        "Check whether other products are missing the same field.",
    ),
    T.MISSING_FIELD: (
        "The API no longer returns this field: an API version change or a renamed field.",
        "Update the field path in the DataSentinel mapping, or fix the integration that "
        "should send it.",
        "Compare a current API response with the API documentation.",
    ),
    T.TYPE_MISMATCH: (
        "The value arrives with the wrong data type (for example a number sent as text), "
        "usually from a serializer or CSV step.",
        "Fix the serializer so the field is sent with its documented type.",
        "Check whether every product has the same type problem.",
    ),
    T.INVALID_VALUE: (
        "The value cannot be read at all (for example letters in a price).",
        "Correct the value at the source and add input validation.",
        "Look at the raw value in the API response.",
    ),
    T.MISSING_VARIANT: (
        "One size or colour was not synced, often because that variant was added after "
        "the product was first published.",
        "Re-sync the product's variants; make the sync send new variants, not only "
        "products.",
        "Check whether the variant is active at the source.",
    ),
    T.UNEXPECTED_VARIANT: (
        "The marketplace has a variant the source does not: created there by hand, or left "
        "over after it was removed at the source.",
        "Remove the variant or add it at the source.",
        "Check when the variant was created on the marketplace.",
    ),
    T.VARIANT_STRUCTURE: (
        "The variant list is missing or malformed in one API's response.",
        "Fix the variant export for this product.",
        "Inspect the product's variant list in the raw API response.",
    ),
}

_FIELD_HINTS: dict[str, tuple[str, str]] = {
    "price": (
        "a price update that did not reach the marketplace, a currency or rounding step, "
        "or a manual edit there",
        "Check the marketplace's price update log and any repricing rules.",
    ),
    "stock": (
        "a stock update that was not sent or was overwritten, a stock buffer or "
        "reservation rule, or a different warehouse",
        "Check the stock sync job and any safety-stock or buffer settings.",
    ),
    "category": (
        "a category mapping table that sends this category to the wrong place",
        "Check the category mapping for the source category.",
    ),
    "brand": (
        "free-text brand entry or a brand mapping that changed spelling",
        "Check the brand mapping list on the marketplace side.",
    ),
}


def _values(item: ClassifiedDiscrepancy) -> str:
    d = item.discrepancy
    where = ".".join(p for p in (d.variant_sku, d.field) if p) or d.sku or "record"
    if d.source_value is None and d.destination_value is None:
        return d.detail
    return f"{where}: source={d.source_value!s} destination={d.destination_value!s}"


def _explain_one(item: ClassifiedDiscrepancy) -> tuple[str, str, list[str]]:
    d = item.discrepancy
    cause, fix, check = _PLAYBOOK[d.type]
    checks = [check]
    if d.type is T.VALUE_MISMATCH and d.field in _FIELD_HINTS:
        hint, field_check = _FIELD_HINTS[d.field]
        if (d.field == "stock" and d.destination_value == 0
                and isinstance(d.source_value, int) and d.source_value > 0):
            cause = ("The destination shows zero stock while the source has stock: a stock "
                     "update that set it to 0, or a sold-out flag that was never cleared.")
        else:
            cause = f"{_values(item)}. Common causes: {hint}."
        checks.insert(0, field_check)
    return cause, fix, checks


class PlaybookInvestigator:
    source: Literal["playbook"] = "playbook"
    model: str | None = None

    def explain(self, case: ProductCase) -> Explanation:
        ordered = sorted(case.findings, key=lambda f: -f.severity.rank)
        causes, fixes, checks = [], [], []
        for item in ordered:
            cause, fix, item_checks = _explain_one(item)
            prefix = f"[{item.discrepancy.type.value}] " if len(ordered) > 1 else ""
            causes.append(prefix + cause)
            if fix not in fixes:
                fixes.append(fix)
            checks += [c for c in item_checks if c not in checks]
        return Explanation(
            likely_cause=" ".join(causes)[:1500],
            suggested_fix=" ".join(fixes)[:1500],
            checks=tuple(checks),
            confidence="low",
        )
