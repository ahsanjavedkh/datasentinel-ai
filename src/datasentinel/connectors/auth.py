"""Turn an AuthConfig (which only names env vars) into secret request headers.

Secrets are read from the environment at connector construction time and kept
inside an AuthHeaders object whose repr() never shows the value. Plain headers
(rather than an httpx.Auth object) work with every HTTP client the connector
may be given: httpx, httpx2, or a test client built on either.
"""

from __future__ import annotations

import base64
import os
from collections.abc import Mapping

from datasentinel.config.models import AuthConfig, AuthType
from datasentinel.connectors.errors import MissingCredentialError


class AuthHeaders:
    """One header carrying a secret value, added to every request."""

    def __init__(self, header_name: str, value: str, kind: str = "header") -> None:
        self._header_name = header_name
        self._value = value
        self._kind = kind

    @property
    def header_name(self) -> str:
        return self._header_name

    def headers(self) -> dict[str, str]:
        return {self._header_name: self._value}

    def __repr__(self) -> str:
        return f"AuthHeaders({self._kind}, header={self._header_name!r}, value='***')"

    __str__ = __repr__


def _read_secret(env: Mapping[str, str], name: str | None) -> str:
    # Model validation guarantees `name` is set for the chosen auth type.
    value = env.get(name or "", "")
    if not value:
        raise MissingCredentialError(f"Environment variable {name} is not set")
    return value


def build_auth(config: AuthConfig, env: Mapping[str, str] | None = None) -> AuthHeaders | None:
    """Return the secret headers for `config`, or None when no auth is needed."""
    env = os.environ if env is None else env

    if config.type is AuthType.NONE:
        return None
    if config.type is AuthType.API_KEY:
        return AuthHeaders(config.header_name or "", _read_secret(env, config.token_env),
                           "api_key")
    if config.type is AuthType.BEARER:
        return AuthHeaders("Authorization", f"Bearer {_read_secret(env, config.token_env)}",
                           "bearer")
    if config.type is AuthType.BASIC:
        user = _read_secret(env, config.username_env)
        password = _read_secret(env, config.password_env)
        token = base64.b64encode(f"{user}:{password}".encode()).decode("ascii")
        return AuthHeaders("Authorization", f"Basic {token}", "basic")
    raise ValueError(f"Unsupported auth type: {config.type}")  # pragma: no cover
