import base64

import pytest

from datasentinel.config.models import AuthConfig
from datasentinel.connectors.auth import build_auth
from datasentinel.connectors.errors import MissingCredentialError


class _Req:
    def __init__(self, auth):
        self.headers = auth.headers()


def _apply(auth) -> _Req:
    return _Req(auth)


def test_none_returns_none():
    assert build_auth(AuthConfig(), env={}) is None


def test_api_key_header():
    cfg = AuthConfig(type="api_key", header_name="X-API-Key", token_env="K")
    req = _apply(build_auth(cfg, env={"K": "secret-1"}))
    assert req.headers["X-API-Key"] == "secret-1"


def test_bearer_header():
    cfg = AuthConfig(type="bearer", token_env="T")
    req = _apply(build_auth(cfg, env={"T": "secret-2"}))
    assert req.headers["Authorization"] == "Bearer secret-2"


def test_basic_header():
    cfg = AuthConfig(type="basic", username_env="U", password_env="P")
    req = _apply(build_auth(cfg, env={"U": "user", "P": "pass"}))
    assert req.headers["Authorization"] == "Basic " + base64.b64encode(b"user:pass").decode()


@pytest.mark.parametrize("env", [{}, {"T": ""}])
def test_missing_or_empty_env_var(env):
    with pytest.raises(MissingCredentialError, match="T is not set"):
        build_auth(AuthConfig(type="bearer", token_env="T"), env=env)


@pytest.mark.parametrize(
    ("cfg", "env"),
    [
        (AuthConfig(type="bearer", token_env="T"), {"T": "secret-3"}),
        (AuthConfig(type="api_key", header_name="X-Key", token_env="T"), {"T": "secret-3"}),
        (AuthConfig(type="basic", username_env="U", password_env="T"), {"U": "u", "T": "secret-3"}),
    ],
)
def test_repr_never_shows_secret(cfg, env):
    auth = build_auth(cfg, env=env)
    assert "secret-3" not in repr(auth)
    assert "secret-3" not in str(auth)
