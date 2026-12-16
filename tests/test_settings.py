from pathlib import Path

import pytest
from pydantic import ValidationError

from datasentinel.core.settings import Settings, get_settings


def test_defaults():
    s = Settings()
    assert s.environment == "local"
    assert s.log_level == "INFO"
    assert s.reports_dir == Path("reports")


def test_env_vars_override_defaults(monkeypatch):
    monkeypatch.setenv("DATASENTINEL_LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("DATASENTINEL_HTTP_TIMEOUT_SECONDS", "3.5")
    s = Settings()
    assert s.log_level == "DEBUG"
    assert s.http_timeout_seconds == 3.5


def test_dotenv_file_is_read(tmp_path):
    (tmp_path / ".env").write_text("DATASENTINEL_ENVIRONMENT=ci\n", encoding="utf-8")
    assert Settings().environment == "ci"  # conftest chdirs into tmp_path


def test_invalid_values_rejected(monkeypatch):
    monkeypatch.setenv("DATASENTINEL_LOG_LEVEL", "LOUD")
    with pytest.raises(ValidationError):
        Settings()


def test_get_settings_is_cached():
    assert get_settings() is get_settings()
