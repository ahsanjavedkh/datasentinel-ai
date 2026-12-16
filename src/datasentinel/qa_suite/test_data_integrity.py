"""Data integrity checks on the configured APIs.

A test fails when the data breaks the business rules: a product with an issue
at or above `rules.fail_on`, unusable records, or an empty API. Issues below the
threshold, and accepted (suppressed) issues, are recorded but do not fail.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest

from datasentinel.qa_suite.conftest import NO_PRODUCTS
from datasentinel.qa_suite.session import QaSession
from datasentinel.rules import ClassifiedDiscrepancy

MAX_LISTED = 10


def _describe(item: ClassifiedDiscrepancy) -> str:
    d = item.discrepancy
    label = "ACCEPTED" if item.suppressed else item.severity.value.upper()
    return f"{label} {d.type.value}: {d.detail}"


def _listing(items: list[ClassifiedDiscrepancy]) -> str:
    text = "; ".join(_describe(i) for i in items[:MAX_LISTED])
    if len(items) > MAX_LISTED:
        text += f"; ... and {len(items) - MAX_LISTED} more"
    return text


def test_source_api_returns_products(qa: QaSession) -> None:
    config, run = qa.require()
    if not run.source.mapping.products:
        pytest.fail(f"'{config.source.name}' returned no products", pytrace=False)


def test_destination_api_returns_products(qa: QaSession) -> None:
    config, run = qa.require()
    if not run.destination.mapping.products:
        pytest.fail(f"'{config.destination.name}' returned no products", pytrace=False)


def test_every_record_has_a_usable_sku(qa: QaSession) -> None:
    _, run = qa.require()
    bad = [f"{side.mapping.api_name} record #{u.index}: {u.reason}"
           for side in (run.source, run.destination) for u in side.mapping.unmappable]
    if bad:
        pytest.fail(f"{len(bad)} record(s) cannot be checked: " + "; ".join(bad[:MAX_LISTED]),
                    pytrace=False)


def test_quality_gate(qa: QaSession) -> None:
    _, run = qa.require()
    rules = run.rules
    if not rules.passed:
        pytest.fail(
            f"verdict FAIL: {len(rules.blocking)} issue(s) at or above "
            f"'{rules.fail_on.value}': {_listing(list(rules.blocking))}",
            pytrace=False,
        )


def test_product(qa: QaSession, sku: str,
                 record_property: Callable[[str, object], None]) -> None:
    _, run = qa.require()
    if sku == NO_PRODUCTS:
        pytest.skip("neither API returned any products")
    issues = qa.issues_for(sku)
    for item in issues:
        record_property("issue", _describe(item))  # visible in the JUnit XML
    blocking = [i for i in issues
                if not i.suppressed and i.severity.at_least(run.rules.fail_on)]
    if blocking:
        pytest.fail(f"{sku}: {_listing(blocking)}", pytrace=False)
