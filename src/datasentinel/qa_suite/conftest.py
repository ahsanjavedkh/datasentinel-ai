"""pytest wiring for the data QA suite: the --ds-config option, the shared run,
and one parametrised test case per product SKU."""

from __future__ import annotations

from pathlib import Path

import pytest
from dotenv import load_dotenv

from datasentinel.core.settings import get_settings
from datasentinel.qa_suite.session import QA_SESSION_KEY, QaSession, load_session

NO_PRODUCTS = "(no products)"


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("datasentinel")
    group.addoption("--ds-config", default=None,
                    help="DataSentinel YAML config (default: DATASENTINEL_CONFIG_PATH)")
    group.addoption("--ds-fail-on", default=None,
                    choices=["critical", "high", "medium", "low", "info"],
                    help="override rules.fail_on from the config")


def _session(config: pytest.Config) -> QaSession:
    if QA_SESSION_KEY not in config.stash:
        load_dotenv(Path.cwd() / ".env")
        path = config.getoption("--ds-config") or get_settings().config_path
        config.stash[QA_SESSION_KEY] = load_session(
            Path(path), fail_on=config.getoption("--ds-fail-on"))
    return config.stash[QA_SESSION_KEY]


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    if "sku" in metafunc.fixturenames:
        skus = _session(metafunc.config).skus or [NO_PRODUCTS]
        metafunc.parametrize("sku", skus, ids=skus)


@pytest.fixture(scope="session")
def qa(request: pytest.FixtureRequest) -> QaSession:
    return _session(request.config)
