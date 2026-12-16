"""Reusable REST API connectors."""

from datasentinel.connectors.errors import (
    AuthenticationError,
    ConnectorError,
    HTTPStatusError,
    InvalidResponseError,
    MissingCredentialError,
    PaginationError,
    RetryExhaustedError,
)
from datasentinel.connectors.rest import FetchResult, RestApiConnector

__all__ = [
    "AuthenticationError",
    "ConnectorError",
    "FetchResult",
    "HTTPStatusError",
    "InvalidResponseError",
    "MissingCredentialError",
    "PaginationError",
    "RestApiConnector",
    "RetryExhaustedError",
]
