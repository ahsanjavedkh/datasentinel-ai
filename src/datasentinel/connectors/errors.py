"""Exceptions raised by connectors.

Messages contain the API name and a *safe* URL (scheme, host and path only;
no query string, no user:password), so they can go into logs and reports.
"""

from __future__ import annotations

from urllib.parse import urlsplit, urlunsplit


def safe_url(url: str) -> str:
    """Strip credentials and query string from a URL for display."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.port:
        host = f"{host}:{parts.port}"
    return urlunsplit((parts.scheme, host, parts.path, "", ""))


class ConnectorError(Exception):
    """Base class for every connector failure."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class MissingCredentialError(ConnectorError):
    """A credential environment variable named in the config is not set."""


class AuthenticationError(ConnectorError):
    """The API rejected our credentials (401/403). Never retried."""


class HTTPStatusError(ConnectorError):
    """A non-retryable HTTP error (most 4xx, or an unexpected redirect)."""


class RetryExhaustedError(ConnectorError):
    """A transient failure (timeout, connection error, 429, 5xx) persisted after all retries."""


class InvalidResponseError(ConnectorError):
    """The response was not JSON or did not have the configured structure."""


class PaginationError(ConnectorError):
    """Paging went wrong: a loop, too many pages, or a next link to another host."""
