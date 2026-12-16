"""Shared pytest fixtures."""

from __future__ import annotations

import logging
import os
from pathlib import Path

import pytest

from datasentinel.core.settings import get_settings

PROJECT_ROOT = Path(__file__).resolve().parent.parent
EXAMPLE_CONFIG = PROJECT_ROOT / "config" / "datasentinel.example.yaml"
_CREDENTIAL_VARS = {"SOURCE_API_KEY", "DESTINATION_API_TOKEN"}


@pytest.fixture(autouse=True)
def _isolate_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Keep tests independent of the developer's real .env and env vars."""
    # VS Code (python.terminal.useEnvFile) and `.\scripts\verify.ps1` put .env values
    # into the shell's environment, where they outrank any .env file a test writes.
    for name in list(os.environ):
        if name.startswith("DATASENTINEL_") or name in _CREDENTIAL_VARS:
            monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)  # no .env in an empty temp dir
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
    # configure_logging() binds a handler to the (per-test) captured stderr; drop it
    # so later tests don't write to a closed stream.
    logging.getLogger("datasentinel").handlers.clear()


@pytest.fixture
def example_config_path() -> Path:
    return EXAMPLE_CONFIG


@pytest.fixture
def valid_config_dict() -> dict:
    return {
        "project": {"name": "test-project"},
        "source": {
            "name": "src",
            "base_url": "http://127.0.0.1:8001",
            "auth": {"type": "api_key", "header_name": "X-API-Key", "token_env": "SRC_KEY"},
        },
        "destination": {
            "name": "dst",
            "base_url": "http://127.0.0.1:8002",
            "auth": {"type": "bearer", "token_env": "DST_TOKEN"},
        },
    }
