"""Integrity score: the share of checked data points that match.

Every mapped field of every source product (and of each of its variants) is one data
point; product presence is one more. A product missing at the destination counts all
of its points as wrong; every other active finding on a source product counts one.
Findings on records the source does not have (unexpected or unmappable at the
destination) count one point each against the score. Accepted (suppressed) findings
do not count. The score is deterministic: the same data always gives the same score.
"""

from __future__ import annotations

from datasentinel.core.enums import DiscrepancyType
from datasentinel.pipeline import RunResult


def integrity_score(run: RunResult) -> float:
    points: dict[str, int] = {}
    for product in run.source.mapping.products:
        own = 1 + len(product.fields) + sum(len(v.fields) for v in product.variants)
        points[product.sku] = points.get(product.sku, 0) + own
    total = sum(points.values())
    if total == 0:
        return 0.0

    wrong = 0
    fully_wrong: set[str] = set()
    for item in run.rules.active:
        d = item.discrepancy
        if d.type is DiscrepancyType.MISSING_IN_DESTINATION and d.sku in points:
            fully_wrong.add(d.sku)
        elif d.sku not in fully_wrong:
            wrong += 1
    wrong += sum(points[s] for s in fully_wrong)
    return round(max(0.0, 100.0 * (total - wrong) / total), 1)
