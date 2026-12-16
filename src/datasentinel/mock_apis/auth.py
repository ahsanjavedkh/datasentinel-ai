"""FastAPI auth dependencies for the mock APIs.

Each factory takes the expected secret and returns a dependency that rejects
requests with a 401. Comparison is constant-time and secrets are never logged
or echoed back in error responses.
"""

from __future__ import annotations

import secrets
from collections.abc import Awaitable, Callable

from fastapi import HTTPException, Security, status
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer

AuthDependency = Callable[..., Awaitable[None]]


def _matches(provided: str | None, expected: str) -> bool:
    if not provided:
        return False
    return secrets.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


def _require_secret(expected: str) -> None:
    if not expected:
        raise ValueError("an expected credential must be provided")


def api_key_auth(expected_key: str, header_name: str = "X-API-Key") -> AuthDependency:
    """Require `header_name: <expected_key>` on every request."""
    _require_secret(expected_key)
    header = APIKeyHeader(name=header_name, auto_error=False)

    async def verify(provided: str | None = Security(header)) -> None:
        if not _matches(provided, expected_key):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or missing API key",
                headers={"WWW-Authenticate": "ApiKey"},
            )

    return verify


def bearer_auth(expected_token: str) -> AuthDependency:
    """Require `Authorization: Bearer <expected_token>` on every request."""
    _require_secret(expected_token)
    scheme = HTTPBearer(auto_error=False)

    async def verify(creds: HTTPAuthorizationCredentials | None = Security(scheme)) -> None:
        token = creds.credentials if creds and creds.scheme.lower() == "bearer" else None
        if not _matches(token, expected_token):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or missing bearer token",
                headers={"WWW-Authenticate": "Bearer"},
            )

    return verify
