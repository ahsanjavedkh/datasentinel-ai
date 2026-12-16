"""Phase 8: explain the likely cause of serious findings (Claude, or a built-in playbook).

Investigation only explains. Detection (Phase 5) and severity (Phase 6) stay
deterministic and are never changed by anything in this package.
"""

from datasentinel.investigation.engine import (
    InvestigationEngine,
    build_investigator,
    select_cases,
)
from datasentinel.investigation.models import (
    Explanation,
    Investigation,
    InvestigationError,
    InvestigationReport,
    ProductCase,
)
from datasentinel.investigation.playbook import PlaybookInvestigator

__all__ = [
    "Explanation",
    "Investigation",
    "InvestigationEngine",
    "InvestigationError",
    "InvestigationReport",
    "PlaybookInvestigator",
    "ProductCase",
    "build_investigator",
    "select_cases",
]
