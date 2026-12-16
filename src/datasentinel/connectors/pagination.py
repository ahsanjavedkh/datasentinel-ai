"""Pagination strategies.

Each strategy is stateless: given the request just made and its response,
it returns the next request, or None when there are no more pages.
Safety checks (loops, page limits, host changes) live in the connector.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.parse import urljoin

from datasentinel.config.models import PaginationConfig, PaginationType
from datasentinel.core.json_path import get_path


@dataclass(frozen=True)
class PageRequest:
    url: str
    params: dict[str, Any] = field(default_factory=dict)

    def key(self) -> tuple[str, tuple[tuple[str, str], ...]]:
        """Identity used for loop detection."""
        return self.url, tuple(sorted((k, str(v)) for k, v in self.params.items()))


class Paginator(Protocol):
    def first(self, url: str) -> PageRequest: ...

    def next(self, current: PageRequest, body: Any, items: list[Any]) -> PageRequest | None: ...


class NoPagination:
    def first(self, url: str) -> PageRequest:
        return PageRequest(url)

    def next(self, current: PageRequest, body: Any, items: list[Any]) -> PageRequest | None:
        return None


class PageNumberPagination:
    """?page=N&page_size=S. Stops on a short or empty page."""

    def __init__(self, cfg: PaginationConfig) -> None:
        self._cfg = cfg

    def first(self, url: str) -> PageRequest:
        return PageRequest(
            url, {self._cfg.page_param: self._cfg.start_page,
                  self._cfg.page_size_param: self._cfg.page_size}
        )

    def next(self, current: PageRequest, body: Any, items: list[Any]) -> PageRequest | None:
        if len(items) < self._cfg.page_size:
            return None
        params = dict(current.params)
        params[self._cfg.page_param] = int(params[self._cfg.page_param]) + 1
        return PageRequest(current.url, params)


class OffsetPagination:
    """?offset=N&limit=S. Stops on a short or empty page."""

    def __init__(self, cfg: PaginationConfig) -> None:
        self._cfg = cfg

    def first(self, url: str) -> PageRequest:
        return PageRequest(
            url, {self._cfg.offset_param: 0, self._cfg.limit_param: self._cfg.page_size}
        )

    def next(self, current: PageRequest, body: Any, items: list[Any]) -> PageRequest | None:
        if len(items) < self._cfg.page_size:
            return None
        params = dict(current.params)
        params[self._cfg.offset_param] = int(params[self._cfg.offset_param]) + len(items)
        return PageRequest(current.url, params)


class NextLinkPagination:
    """Follows a URL (absolute or relative) found at `next_link_path` in the body."""

    def __init__(self, cfg: PaginationConfig) -> None:
        self._cfg = cfg

    def first(self, url: str) -> PageRequest:
        return PageRequest(url, {self._cfg.page_size_param: self._cfg.page_size})

    def next(self, current: PageRequest, body: Any, items: list[Any]) -> PageRequest | None:
        link = get_path(body, self._cfg.next_link_path, default=None)
        if not link or not isinstance(link, str):
            return None
        return PageRequest(urljoin(current.url, link))


def make_paginator(cfg: PaginationConfig) -> Paginator:
    strategies: dict[PaginationType, type] = {
        PaginationType.NONE: NoPagination,
        PaginationType.PAGE: PageNumberPagination,
        PaginationType.OFFSET: OffsetPagination,
        PaginationType.NEXT_LINK: NextLinkPagination,
    }
    strategy = strategies[cfg.type]
    return strategy() if strategy is NoPagination else strategy(cfg)
