"""Selects the products worth explaining and asks an investigator about each one.

Selection is deterministic: non-suppressed findings at or above `min_severity`,
grouped by SKU, most severe products first (ties by SKU), at most `max_products`.
If Claude fails for a product, that product gets the playbook explanation with a
note; after a fatal failure (bad key, unknown model, no network) Claude is not
called again for the rest of the run.
"""

from __future__ import annotations

import os
from collections.abc import Mapping

from datasentinel.config.models import InvestigationConfig
from datasentinel.core.logging import get_logger
from datasentinel.investigation.models import (
    Investigation,
    InvestigationError,
    InvestigationReport,
    Investigator,
    ProductCase,
)
from datasentinel.investigation.playbook import PlaybookInvestigator
from datasentinel.pipeline import RunResult

log = get_logger("investigation")


def select_cases(
    run: RunResult, config: InvestigationConfig
) -> tuple[list[ProductCase], list[str]]:
    """(cases to investigate, SKUs left out by max_products)."""
    by_sku: dict[str, list] = {}
    for item in run.rules.active:
        sku = item.discrepancy.sku
        if sku and item.severity.at_least(config.min_severity):
            by_sku.setdefault(sku, []).append(item)

    def records(products, sku):
        return tuple(p for p in products if p.sku == sku)

    cases = [
        ProductCase(
            sku=sku,
            source_name=run.source.mapping.api_name,
            destination_name=run.destination.mapping.api_name,
            findings=tuple(items),
            source_records=records(run.source.mapping.products, sku),
            destination_records=records(run.destination.mapping.products, sku),
        )
        for sku, items in by_sku.items()
    ]
    cases.sort(key=lambda c: (-c.severity.rank, c.sku))
    limit = config.max_products
    return cases[:limit], [c.sku for c in cases[limit:]]


def build_investigator(config: InvestigationConfig, env: Mapping[str, str] | None = None,
                       client: object | None = None) -> tuple[Investigator, str | None]:
    """The investigator for this run, plus a note when the playbook is used instead."""
    env = os.environ if env is None else env
    if config.provider == "playbook":
        return PlaybookInvestigator(), None
    api_key = env.get(config.api_key_env) or None
    if config.provider == "auto" and not api_key and client is None:
        return PlaybookInvestigator(), (
            f"{config.api_key_env} is not set: explanations come from the built-in playbook. "
            "Set it (or use provider: claude after `ant auth login`) to ask Claude.")
    from datasentinel.investigation.claude import ClaudeInvestigator, make_client

    try:
        return ClaudeInvestigator(config, client or make_client(config, api_key)), None
    except InvestigationError as exc:
        return PlaybookInvestigator(), f"Claude is unavailable ({exc}); using the playbook."


class InvestigationEngine:
    def __init__(self, config: InvestigationConfig, investigator: Investigator,
                 note: str | None = None) -> None:
        self._config = config
        self._investigator = investigator
        self._playbook = PlaybookInvestigator()
        self._notes = [note] if note else []

    def investigate(self, run: RunResult) -> InvestigationReport:
        cases, left_out = select_cases(run, self._config)
        items: list[Investigation] = []
        claude_usable = self._investigator.source == "claude"
        for case in cases:
            note = None
            if claude_usable:
                try:
                    explanation = self._investigator.explain(case)
                    items.append(Investigation(case.sku, case.severity, len(case.findings),
                                               explanation, "claude", self._investigator.model))
                    continue
                except InvestigationError as exc:
                    note = f"Claude: {exc}; playbook used instead"
                    log.warning("%s: %s", case.sku, note)
                    if exc.fatal:
                        claude_usable = False
                        self._notes.append(f"Claude stopped after {case.sku}: {exc}")
            items.append(Investigation(case.sku, case.severity, len(case.findings),
                                       self._playbook.explain(case), "playbook", None, note))
        if left_out:
            self._notes.append(f"{len(left_out)} more product(s) not investigated "
                               f"(max_products={self._config.max_products})")
        uses_claude = self._investigator.source == "claude"
        return InvestigationReport(
            provider="claude" if uses_claude else "playbook",
            model=self._config.model if uses_claude else None,
            min_severity=self._config.min_severity,
            items=tuple(items),
            not_investigated=tuple(left_out),
            notes=tuple(self._notes),
        )
