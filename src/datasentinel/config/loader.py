"""Read a YAML file and validate it into a DataSentinelConfig."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import ValidationError

from datasentinel.config.models import DataSentinelConfig


class ConfigError(Exception):
    """Raised when a configuration file is missing, unreadable or invalid."""


def load_config(path: str | Path) -> DataSentinelConfig:
    """Load and validate a run configuration from a YAML file."""
    path = Path(path)
    if not path.is_file():
        raise ConfigError(f"Config file not found: {path}")

    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"Invalid YAML in {path}: {exc}") from exc

    if not isinstance(raw, dict):
        raise ConfigError(f"Config root in {path} must be a mapping")

    try:
        return DataSentinelConfig.model_validate(raw)
    except ValidationError as exc:
        raise ConfigError(f"Invalid configuration in {path}:\n{exc}") from exc
