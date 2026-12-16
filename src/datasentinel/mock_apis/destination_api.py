"""Mock DESTINATION API: a marketplace holding the synced (and corrupted) copy.

It deliberately uses a different schema and pagination style from the source:
Auth:        `Authorization: Bearer <token>`
Endpoint:    GET /api/v1/items?offset=0&limit=5   (offset pagination + next link)
Response:    {"data": [...], "meta": {"offset", "limit", "total"},
              "links": {"next": "<absolute url>" | null}}
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import RedirectResponse

from datasentinel import __version__
from datasentinel.mock_apis.auth import bearer_auth
from datasentinel.mock_apis.data import Product, destination_items
from datasentinel.mock_apis.faults import FaultConfig, install_faults

DEFAULT_LIMIT = 5
MAX_LIMIT = 50


def create_destination_app(
    bearer_token: str,
    *,
    faults: FaultConfig | None = None,
    items: list[Product] | Callable[[], list[Product]] | None = None,
    title: str = "DataSentinel Mock Destination API",
    available: Callable[[], bool] | None = None,
) -> FastAPI:
    """Build the destination API.

    `items` overrides the seed data: a list (tests), or a function called on every
    request (the drifting demo). `available` returning False answers 503, like an
    outage.
    """
    catalogue = items if items is not None else destination_items()
    require_token = bearer_auth(bearer_token)

    app = FastAPI(title=title, version=__version__)

    @app.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse("/docs")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "destination"}

    @app.get("/api/v1/items", dependencies=[Depends(require_token)])
    def list_items(
        request: Request,
        offset: int = Query(0, ge=0),
        limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    ) -> dict[str, Any]:
        if available is not None and not available():
            raise HTTPException(status_code=503, detail="marketplace temporarily unavailable")
        current = catalogue() if callable(catalogue) else catalogue
        total = len(current)
        next_offset = offset + limit
        next_link = (
            str(request.url.include_query_params(offset=next_offset, limit=limit))
            if next_offset < total
            else None
        )
        return {
            "data": current[offset:next_offset],
            "meta": {"offset": offset, "limit": limit, "total": total},
            "links": {"next": next_link},
        }

    install_faults(app, faults or FaultConfig())
    return app
