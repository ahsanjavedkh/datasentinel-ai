"""Add the drifting demo stores (config/demo/*.yaml) as connections."""

from __future__ import annotations

from pathlib import Path

from datasentinel.mock_apis.drift import DEMO_STORES
from datasentinel.monitor.service import MonitorService
from datasentinel.monitor.store import Integration


def add_demo_connections(service: MonitorService, folder: Path,
                         interval_minutes: float) -> list[Integration]:
    """Register each demo store that is not a connection yet. Safe to call every start."""
    known = {Path(i.config_path).resolve() for i in service.store.list_integrations()}
    added = []
    for store in DEMO_STORES:
        path = folder / store.config_file
        if not path.is_file() or path.resolve() in known:
            continue
        added.append(service.register(
            path, name=f"{store.shop} → {store.marketplace}", integration_id=f"demo-{store.id}",
            interval_minutes=interval_minutes, source_platform="demo_shop",
            destination_platform="demo_marketplace"))
    return added
