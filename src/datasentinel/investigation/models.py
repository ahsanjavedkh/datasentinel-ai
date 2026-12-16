"""Types for Phase 8: one investigation per product with serious findings."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator

from datasentinel.core.enums import Severity
from datasentinel.mapping.models import CanonicalProduct
from datasentinel.rules import ClassifiedDiscrepancy

MAX_CHECKS = 5


class Explanation(BaseModel):
    """What an investigator returns. Claude's JSON is validated against this."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    likely_cause: str = Field(min_length=1, max_length=1500)
    suggested_fix: str = Field(min_length=1, max_length=1500)
    checks: tuple[str, ...] = ()
    confidence: Literal["low", "medium", "high"]

    @field_validator("checks")
    @classmethod
    def _limit_checks(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(c.strip() for c in value if c.strip())[:MAX_CHECKS]


@dataclass(frozen=True)
class ProductCase:
    """Everything known about one product's findings: the investigator's input."""

    sku: str
    source_name: str
    destination_name: str
    findings: tuple[ClassifiedDiscrepancy, ...]
    source_records: tuple[CanonicalProduct, ...] = ()
    destination_records: tuple[CanonicalProduct, ...] = ()

    @property
    def severity(self) -> Severity:
        return max((f.severity for f in self.findings), key=lambda s: s.rank)


@dataclass(frozen=True)
class Investigation:
    sku: str
    severity: Severity
    findings: int
    explanation: Explanation
    source: Literal["claude", "playbook"]
    model: str | None = None      # Claude model that answered (None for the playbook)
    note: str | None = None       # why the playbook was used instead of Claude, if it was

    def to_dict(self) -> dict[str, Any]:
        return {
            "sku": self.sku,
            "severity": self.severity.value,
            "findings": self.findings,
            "source": self.source,
            "model": self.model,
            "note": self.note,
            **self.explanation.model_dump(mode="json"),
        }


@dataclass(frozen=True)
class InvestigationReport:
    provider: Literal["claude", "playbook"]
    model: str | None
    min_severity: Severity
    items: tuple[Investigation, ...] = ()
    not_investigated: tuple[str, ...] = ()   # SKUs over the max_products limit
    notes: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "model": self.model,
            "min_severity": self.min_severity.value,
            "notes": list(self.notes),
            "not_investigated": list(self.not_investigated),
            "items": [i.to_dict() for i in self.items],
        }


class InvestigationError(Exception):
    """An investigator could not explain a case. `fatal` stops further attempts."""

    def __init__(self, message: str, *, fatal: bool = False) -> None:
        super().__init__(message)
        self.fatal = fatal


class Investigator(Protocol):
    source: Literal["claude", "playbook"]
    model: str | None

    def explain(self, case: ProductCase) -> Explanation: ...
