"""The end-to-end run: fetch both APIs -> map both sides -> compare -> classify.

This is the one place that wires the phases together, so the CLI, the
automated tests (Phase 7) and the dashboard (Phase 9) all run exactly the
same steps.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass

import httpx

from datasentinel.comparison import ComparisonEngine, ComparisonResult
from datasentinel.config.models import ApiEndpointConfig, DataSentinelConfig, SideMapping
from datasentinel.connectors import FetchResult, RestApiConnector
from datasentinel.core.enums import Severity
from datasentinel.mapping.engine import FieldMapper
from datasentinel.mapping.models import MappingResult
from datasentinel.rules import RulesEngine, RulesResult


class PipelineError(Exception):
    """The configuration cannot be run end to end (for example, no mapping section)."""


@dataclass(frozen=True)
class SideRun:
    fetch: FetchResult
    mapping: MappingResult


@dataclass(frozen=True)
class RunResult:
    source: SideRun
    destination: SideRun
    comparison: ComparisonResult
    rules: RulesResult


def apply_fail_on(config: DataSentinelConfig, fail_on: str | None) -> DataSentinelConfig:
    """Copy of `config` with rules.fail_on replaced; None (or "config") keeps the YAML value."""
    if not fail_on or fail_on == "config":
        return config
    rules = config.rules.model_copy(update={"fail_on": Severity(fail_on)})
    return config.model_copy(update={"rules": rules})


def _run_side(
    endpoint: ApiEndpointConfig,
    side_mapping: SideMapping,
    *,
    env: Mapping[str, str] | None,
    client: httpx.Client | None,
    sleep: Callable[[float], None],
) -> SideRun:
    with RestApiConnector(endpoint, env=env, http_client=client, sleep=sleep) as connector:
        fetched = connector.fetch_products()
    mapped = FieldMapper(side_mapping).map_records(endpoint.name, fetched.items)
    return SideRun(fetched, mapped)


def run_pipeline(
    config: DataSentinelConfig,
    *,
    env: Mapping[str, str] | None = None,
    source_client: httpx.Client | None = None,
    destination_client: httpx.Client | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> RunResult:
    """Fetch, map, compare and classify severity.

    Raises ConnectorError subclasses on transport problems.
    """
    if config.mapping is None:
        raise PipelineError("the configuration has no 'mapping' section")

    source = _run_side(config.source, config.mapping.source,
                       env=env, client=source_client, sleep=sleep)
    destination = _run_side(config.destination, config.mapping.destination,
                            env=env, client=destination_client, sleep=sleep)
    comparison = ComparisonEngine(config.comparison).compare(source.mapping, destination.mapping)
    rules = RulesEngine(config.rules).classify(comparison)
    return RunResult(source, destination, comparison, rules)
