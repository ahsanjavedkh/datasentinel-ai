"""Runtime settings loaded from environment variables and an optional .env file.

Only non-secret runtime knobs live here. API credentials are resolved
separately, by name, from the environment when a connector needs them.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


class Settings(BaseSettings):
    """Application settings. Every field maps to a DATASENTINEL_* env var."""

    model_config = SettingsConfigDict(
        env_prefix="DATASENTINEL_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: Literal["local", "ci", "staging", "production"] = "local"
    log_level: LogLevel = "INFO"
    config_path: Path = Path("config/datasentinel.example.yaml")
    reports_dir: Path = Path("reports")
    data_dir: Path = Path("data")  # Phase 9: monitoring database (data/datasentinel.db)
    http_timeout_seconds: float = Field(default=10.0, gt=0, le=300)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached Settings instance (call get_settings.cache_clear() in tests)."""
    return Settings()
