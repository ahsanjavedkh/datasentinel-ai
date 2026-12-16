"""One DataSentinel run shared by every test in the QA suite.

The pipeline runs once per pytest session: either up front by `datasentinel qa`
(handed over through PreloadedSession) or lazily by the suite's conftest when
pytest is started directly. Connection or config problems are stored, not
raised, so every test can report them clearly instead of crashing collection.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from datasentinel.config.loader import ConfigError, load_config
from datasentinel.config.models import DataSentinelConfig
from datasentinel.connectors import ConnectorError
from datasentinel.pipeline import PipelineError, RunResult, apply_fail_on, run_pipeline
from datasentinel.rules import ClassifiedDiscrepancy


@dataclass
class QaSession:
    config_path: Path
    config: DataSentinelConfig | None = None
    run: RunResult | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and self.run is not None

    def require(self) -> tuple[DataSentinelConfig, RunResult]:
        """The config and run, or fail the calling test with the stored error."""
        if not self.ok or self.config is None or self.run is None:
            pytest.fail(f"DataSentinel run failed: {self.error}", pytrace=False)
        return self.config, self.run

    @property
    def skus(self) -> list[str]:
        """Every SKU seen on either side, sorted: one test case each."""
        if not self.ok or self.run is None:
            return []
        c = self.run.comparison
        found = set(c.matched_skus) | set(c.missing_in_destination)
        found |= set(c.unexpected_in_destination)
        found |= {d.sku for d in c.discrepancies if d.sku}
        return sorted(found)

    def issues_for(self, sku: str) -> list[ClassifiedDiscrepancy]:
        if self.run is None:
            return []
        return [c for c in self.run.rules.items if c.discrepancy.sku == sku]


def load_session(config_path: Path, *, fail_on: str | None = None,
                 env: dict[str, str] | None = None) -> QaSession:
    """Load the config and run the pipeline, capturing expected failures."""
    session = QaSession(config_path=config_path)
    try:
        config = apply_fail_on(load_config(config_path), fail_on)
        session.config = config
        session.run = run_pipeline(config, env=env)
    except (ConfigError, ConnectorError, PipelineError) as exc:
        session.error = str(exc)
    return session


QA_SESSION_KEY = pytest.StashKey[QaSession]()


class PreloadedSession:
    """pytest plugin that hands an already-finished run to the suite."""

    def __init__(self, session: QaSession) -> None:
        self.session = session

    def pytest_configure(self, config: pytest.Config) -> None:
        config.stash[QA_SESSION_KEY] = self.session
