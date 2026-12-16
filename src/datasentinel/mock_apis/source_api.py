"""Mock SOURCE API: a shop/PIM exposing the "truth" product catalogue.

Auth:        `X-API-Key` header
Endpoint:    GET /products?page=1&page_size=5   (page-number pagination)
Response:    {"items": [...], "page", "page_size", "total", "total_pages"}
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from fastapi import Depends, FastAPI, Query
from fastapi.responses import RedirectResponse

from datasentinel import __version__
from datasentinel.mock_apis.auth import api_key_auth
from datasentinel.mock_apis.data import Product, source_products
from datasentinel.mock_apis.faults import FaultConfig, install_faults

DEFAULT_PAGE_SIZE = 5
MAX_PAGE_SIZE = 100


def create_source_app(
    api_key: str,
    *,
    faults: FaultConfig | None = None,
    products: list[Product] | Callable[[], list[Product]] | None = None,
    title: str = "DataSentinel Mock Source API",
) -> FastAPI:
    """Build the source API.

    `products` overrides the seed data: a list (tests), or a function called on every
    request, so the catalogue can change while the server runs (the drifting demo).
    """
    catalogue = products if products is not None else source_products()
    require_key = api_key_auth(api_key)

    app = FastAPI(title=title, version=__version__)

    @app.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse("/docs")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "source"}

    @app.get("/products", dependencies=[Depends(require_key)])
    def list_products(
        page: int = Query(1, ge=1),
        page_size: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    ) -> dict[str, Any]:
        current = catalogue() if callable(catalogue) else catalogue
        total = len(current)
        start = (page - 1) * page_size
        return {
            "items": current[start : start + page_size],
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": math.ceil(total / page_size),
        }

    install_faults(app, faults or FaultConfig())
    return app
