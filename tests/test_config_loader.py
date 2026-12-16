import copy

import pytest
import yaml

from datasentinel.config.loader import ConfigError, load_config
from datasentinel.config.models import AuthConfig, AuthType, DataSentinelConfig


def _write(tmp_path, data, name="cfg.yaml"):
    path = tmp_path / name
    path.write_text(yaml.safe_dump(data) if not isinstance(data, str) else data, encoding="utf-8")
    return path


def test_example_config_is_valid(example_config_path):
    cfg = load_config(example_config_path)
    assert cfg.project.match_key == "sku"
    assert cfg.source.auth.type is AuthType.API_KEY
    assert cfg.destination.auth.referenced_env_vars() == ["DESTINATION_API_TOKEN"]


def test_load_valid_dict(tmp_path, valid_config_dict):
    cfg = load_config(_write(tmp_path, valid_config_dict))
    assert isinstance(cfg, DataSentinelConfig)
    assert cfg.source.products_path == "/products"
    assert cfg.source.timeout_seconds == 10.0


def test_missing_file(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path / "nope.yaml")


def test_malformed_yaml(tmp_path):
    with pytest.raises(ConfigError, match="Invalid YAML"):
        load_config(_write(tmp_path, "project: [unclosed"))


def test_non_mapping_root(tmp_path):
    with pytest.raises(ConfigError, match="mapping"):
        load_config(_write(tmp_path, "- just\n- a list\n"))


def test_unknown_keys_rejected(tmp_path, valid_config_dict):
    data = copy.deepcopy(valid_config_dict)
    data["source"]["base_ulr"] = "typo"
    with pytest.raises(ConfigError, match="base_ulr"):
        load_config(_write(tmp_path, data))


def test_same_source_and_destination_name_rejected(tmp_path, valid_config_dict):
    data = copy.deepcopy(valid_config_dict)
    data["destination"]["name"] = "src"
    with pytest.raises(ConfigError, match="different names"):
        load_config(_write(tmp_path, data))


def test_bad_products_path_rejected(tmp_path, valid_config_dict):
    data = copy.deepcopy(valid_config_dict)
    data["source"]["products_path"] = "products"
    with pytest.raises(ConfigError, match="products_path"):
        load_config(_write(tmp_path, data))


@pytest.mark.parametrize(
    ("auth", "missing"),
    [
        ({"type": "api_key", "token_env": "K"}, "header_name"),
        ({"type": "bearer"}, "token_env"),
        ({"type": "basic", "username_env": "U"}, "password_env"),
    ],
)
def test_auth_required_fields(auth, missing):
    with pytest.raises(ValueError, match=missing):
        AuthConfig(**auth)


def test_auth_rejects_literal_secret_in_env_field():
    # A raw token pasted where an env var NAME belongs must fail validation.
    with pytest.raises(ValueError):
        AuthConfig(type="bearer", token_env="sk-live-abc123")  # noqa: S106 - fake value


def test_auth_none_needs_nothing():
    assert AuthConfig().referenced_env_vars() == []
