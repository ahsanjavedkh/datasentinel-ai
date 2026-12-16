"""Reusable REST API connector: auth, pagination, retries, timeouts, validation.

One RestApiConnector talks to one ApiEndpointConfig. It returns raw product
dicts exactly as the API sent them; it never fixes, de-duplicates or
re-shapes data, because silent corruption is exactly what we want to detect.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx

from datasentinel import __version__
from datasentinel.config.models import ApiEndpointConfig
from datasentinel.connectors.auth import build_auth
from datasentinel.connectors.errors import (
    AuthenticationError,
    HTTPStatusError,
    InvalidResponseError,
    PaginationError,
    RetryExhaustedError,
    safe_url,
)
from datasentinel.connectors.pagination import PageRequest, make_paginator
from datasentinel.core.json_path import get_path
from datasentinel.core.logging import get_logger

# Test clients (Starlette's TestClient) may be built on httpx2 instead of httpx;
# catch network errors from whichever library is installed.
_TIMEOUT_ERRORS: tuple[type[BaseException], ...] = (httpx.TimeoutException,)
_TRANSPORT_ERRORS: tuple[type[BaseException], ...] = (httpx.TransportError,)
try:  # pragma: no cover - depends on installed packages
    import httpx2

    _TIMEOUT_ERRORS += (httpx2.TimeoutException,)
    _TRANSPORT_ERRORS += (httpx2.TransportError,)
except ImportError:  # pragma: no cover
    pass

RETRYABLE_STATUSES = frozenset({429, 500, 502, 503, 504})
_NOT_FOUND = object()

Record = dict[str, Any]


@dataclass(frozen=True)
class FetchResult:
    api_name: str
    items: list[Record]
    pages: int
    requests: int  # includes retries
    elapsed_seconds: float


def _origin(url: str) -> tuple[str, str, int | None]:
    parts = urlsplit(url)
    port = parts.port or {"http": 80, "https": 443}.get(parts.scheme)
    return parts.scheme, (parts.hostname or "").lower(), port


def _parse_retry_after(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        return None  # HTTP-date form: fall back to exponential backoff


class RestApiConnector:
    """Fetches every product from one REST API.

    `env` overrides os.environ for credentials, `http_client` lets tests inject
    a client (it is then not closed by us), `sleep` lets tests skip real waits.
    """

    def __init__(
        self,
        endpoint: ApiEndpointConfig,
        *,
        env: Mapping[str, str] | None = None,
        http_client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._endpoint = endpoint
        self._auth = build_auth(endpoint.auth, env)
        self._paginator = make_paginator(endpoint.pagination)
        self._sleep = sleep
        self._origin = _origin(endpoint.products_url)
        self._timeout = float(endpoint.timeout_seconds)  # plain seconds: valid for httpx and httpx2
        self._headers = {
            "Accept": "application/json",
            "User-Agent": f"DataSentinel/{__version__}",
            **endpoint.headers,
            **(self._auth.headers() if self._auth else {}),
        }
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(
            verify=endpoint.verify_tls, follow_redirects=False
        )
        self._log = get_logger(f"connectors.{endpoint.name}")
        self._request_count = 0

    # -- lifecycle ---------------------------------------------------------
    @property
    def name(self) -> str:
        return self._endpoint.name

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> RestApiConnector:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # -- public API --------------------------------------------------------
    def fetch_products(self) -> FetchResult:
        """Fetch all pages and return every product record."""
        start = time.perf_counter()
        self._request_count = 0
        items: list[Record] = []
        pages = 0
        for page in self.iter_pages():
            items.extend(page)
            pages += 1
        elapsed = time.perf_counter() - start
        self._log.info(
            "Fetched %d items from %s in %d page(s), %d request(s), %.2fs",
            len(items), self.name, pages, self._request_count, elapsed,
        )
        return FetchResult(self.name, items, pages, self._request_count, elapsed)

    def iter_pages(self) -> Iterator[list[Record]]:
        """Yield the product list of each page in order."""
        max_pages = self._endpoint.pagination.max_pages
        request: PageRequest | None = self._paginator.first(self._endpoint.products_url)
        seen: set[tuple] = set()
        pages = 0

        while request is not None:
            if request.key() in seen:
                raise PaginationError(
                    f"{self.name}: pagination loop detected at {safe_url(request.url)}"
                )
            if pages >= max_pages:
                raise PaginationError(f"{self.name}: exceeded max_pages={max_pages}")
            if _origin(request.url) != self._origin:
                raise PaginationError(
                    f"{self.name}: refusing to follow next link to another host "
                    f"({safe_url(request.url)}); credentials would leak"
                )
            seen.add(request.key())

            body = self._get_json(request)
            items = self._extract_items(body, request)
            pages += 1
            self._log.debug("%s page %d: %d items", self.name, pages, len(items))
            yield items
            request = self._paginator.next(request, body, items)

    # -- internals ---------------------------------------------------------
    def _get_json(self, request: PageRequest) -> Any:
        policy = self._endpoint.retry
        url = safe_url(request.url)
        reason = "unknown error"

        for attempt in range(1, policy.max_attempts + 1):
            self._request_count += 1
            retry_after: float | None = None
            try:
                response = self._client.get(
                    request.url,
                    params=request.params or None,
                    headers=self._headers,
                    timeout=self._timeout,
                )
            except _TIMEOUT_ERRORS as exc:
                reason = f"timeout ({type(exc).__name__})"
            except _TRANSPORT_ERRORS as exc:
                reason = f"connection error ({type(exc).__name__})"
            else:
                status = response.status_code
                if status in (401, 403):
                    raise AuthenticationError(
                        f"{self.name}: HTTP {status} from {url}; check credentials",
                        status_code=status,
                    )
                if status in RETRYABLE_STATUSES:
                    reason = f"HTTP {status}"
                    retry_after = _parse_retry_after(response.headers.get("Retry-After"))
                elif status >= 300:
                    raise HTTPStatusError(
                        f"{self.name}: HTTP {status} from {url}", status_code=status
                    )
                else:
                    return self._parse_json(response, url)

            if attempt < policy.max_attempts:
                delay = policy.backoff_seconds * (2 ** (attempt - 1))
                if retry_after is not None:
                    delay = retry_after
                delay = min(delay, policy.max_backoff_seconds)
                self._log.warning(
                    "%s: %s on %s (attempt %d/%d), retrying in %.2fs",
                    self.name, reason, url, attempt, policy.max_attempts, delay,
                )
                self._sleep(delay)

        raise RetryExhaustedError(
            f"{self.name}: giving up on {url} after {policy.max_attempts} attempt(s): {reason}"
        )

    def _parse_json(self, response: httpx.Response, url: str) -> Any:
        try:
            return response.json()
        except ValueError as exc:
            raise InvalidResponseError(f"{self.name}: response from {url} is not JSON") from exc

    def _extract_items(self, body: Any, request: PageRequest) -> list[Record]:
        path = self._endpoint.items_path
        items = body if path is None else get_path(body, path, default=_NOT_FOUND)
        url = safe_url(request.url)
        if items is _NOT_FOUND:
            raise InvalidResponseError(f"{self.name}: '{path}' not found in response from {url}")
        if not isinstance(items, list):
            raise InvalidResponseError(
                f"{self.name}: expected a list at '{path or '<root>'}' from {url}, "
                f"got {type(items).__name__}"
            )
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                raise InvalidResponseError(
                    f"{self.name}: item {index} from {url} is {type(item).__name__}, not an object"
                )
        return items
