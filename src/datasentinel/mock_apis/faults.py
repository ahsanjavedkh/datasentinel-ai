"""Optional fault injection so the Phase 3 connector can be tested against
slow responses, server errors and rate limiting.

Faults apply to every request except /health. The first `fail_first_n`
requests get `fail_status`; every request is delayed by `delay_seconds`.
"""

from __future__ import annotations

import asyncio
import itertools
from dataclasses import dataclass

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

ALLOWED_FAIL_STATUSES = frozenset({429, 500, 502, 503, 504})


@dataclass(frozen=True)
class FaultConfig:
    delay_seconds: float = 0.0
    fail_first_n: int = 0
    fail_status: int = 503

    def __post_init__(self) -> None:
        if self.delay_seconds < 0:
            raise ValueError("delay_seconds must be >= 0")
        if self.fail_first_n < 0:
            raise ValueError("fail_first_n must be >= 0")
        if self.fail_status not in ALLOWED_FAIL_STATUSES:
            allowed = sorted(ALLOWED_FAIL_STATUSES)
            raise ValueError(f"fail_status must be one of {allowed}")

    @property
    def active(self) -> bool:
        return self.delay_seconds > 0 or self.fail_first_n > 0


def install_faults(app: FastAPI, faults: FaultConfig) -> None:
    """Attach fault-injection middleware to `app` (no-op if nothing is configured)."""
    if not faults.active:
        return

    counter = itertools.count(1)

    @app.middleware("http")
    async def inject_faults(request: Request, call_next):
        if request.url.path == "/health":
            return await call_next(request)

        request_number = next(counter)
        if faults.delay_seconds:
            await asyncio.sleep(faults.delay_seconds)

        if request_number <= faults.fail_first_n:
            headers = {"Retry-After": "1"} if faults.fail_status == 429 else None
            return JSONResponse(
                {"detail": f"Injected fault on request {request_number}"},
                status_code=faults.fail_status,
                headers=headers,
            )
        return await call_next(request)
