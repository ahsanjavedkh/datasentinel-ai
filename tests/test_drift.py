"""Drifting demo stores (Phase 9 step 5).

The demo stores change over time, so the tests drive a fake clock by hand. The key
test checks the real pipeline (HTTP, mapping, comparison) against the stores' own
list of what is broken, after every change: the dashboard must show exactly that.
"""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import yaml

from datasentinel.config.loader import load_config
from datasentinel.mock_apis.__main__ import main as mocks_main
from datasentinel.mock_apis.drift import (
    DEMO_STORES,
    PROBLEMS,
    DemoWorld,
    DriftingStore,
    create_demo_app,
)
from datasentinel.mock_apis.server import serve_in_background
from datasentinel.monitor import MonitorService, Store
from datasentinel.monitor.demo import add_demo_connections
from datasentinel.pipeline import run_pipeline

KEY = "demo-test-key-51c2"
TOKEN = "demo-test-token-8d0e"  # noqa: S105 - test value
DEMO_DIR = Path(__file__).parent.parent / "config" / "demo"
FAST_RETRY = {"max_attempts": 1, "backoff_seconds": 0.01}


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def tick(self, seconds: float = 60.0) -> None:
        self.now += seconds


def _history(spec, ticks: int) -> list[tuple[int, list[str]]]:
    clock = FakeClock()
    store = DriftingStore(spec, clock=clock)
    out = []
    for _ in range(ticks):
        clock.tick()
        out.append((store.tick, store.broken_skus()))
    return out


def test_same_seed_same_story():
    for spec in DEMO_STORES:
        assert _history(spec, 15) == _history(spec, 15)


def test_data_changes_problems_appear_and_get_repaired():
    clock = FakeClock()
    store = DriftingStore(DEMO_STORES[1], clock=clock)
    before = store.source_products()
    seen: list[set[str]] = []
    kinds: set[str] = set()
    for _ in range(40):
        clock.tick()
        seen.append(set(store.broken_skus()))
        kinds |= {p.kind for p in store.problems.values()}
    assert store.tick == 3 + 40  # three warm-up changes, then one per minute
    assert store.source_products() != before  # sales, deliveries, price changes
    appeared = any(b - a for a, b in zip(seen, seen[1:], strict=False))
    repaired = any(a - b for a, b in zip(seen, seen[1:], strict=False))
    assert appeared and repaired
    assert len(kinds) >= 4 and kinds <= set(PROBLEMS)
    assert all(len(s) <= DEMO_STORES[1].max_problems for s in seen)


def test_time_only_moves_with_the_clock_and_catch_up_is_capped():
    clock = FakeClock()
    store = DriftingStore(DEMO_STORES[0], clock=clock)
    store.source_products()
    store.destination_items()
    assert store.tick == 3
    clock.tick(59)
    assert store.status()["tick"] == 3
    clock.tick(1)
    assert store.status()["tick"] == 4
    clock.tick(60 * 1000)  # laptop asleep for 16 hours
    assert store.status()["tick"] == 4 + 30


def test_stores_differ_in_how_reliable_they_are():
    calm = max(len(s) for _, s in _history(DEMO_STORES[0], 60))
    chaotic = max(len(s) for _, s in _history(DEMO_STORES[2], 60))
    assert calm <= DEMO_STORES[0].max_problems < chaotic


def test_one_store_has_short_outages():
    clock = FakeClock()
    store = DriftingStore(DEMO_STORES[2], clock=clock)
    states = []
    for _ in range(80):
        clock.tick()
        states.append(store.marketplace_up())
    assert False in states and states.count(True) > 60
    assert DEMO_STORES[0].outage_chance == 0 and DEMO_STORES[1].outage_chance == 0


def _config_for(store_id: str, base_url: str, folder: Path) -> Path:
    data = yaml.safe_load((DEMO_DIR / f"{store_id}.yaml").read_text(encoding="utf-8"))
    data["source"]["base_url"] = f"{base_url}/{store_id}/shop"
    data["destination"]["base_url"] = f"{base_url}/{store_id}/market"
    for side in ("source", "destination"):
        data[side]["retry"] = FAST_RETRY
    path = folder / f"{store_id}.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def test_checks_find_exactly_what_the_demo_broke(tmp_path):
    """Ground truth: after every change, the real pipeline reports exactly the broken SKUs."""
    clock = FakeClock()
    world = DemoWorld(clock=clock)
    env = {"SOURCE_API_KEY": KEY, "DESTINATION_API_TOKEN": TOKEN}
    with serve_in_background(create_demo_app(KEY, TOKEN, world)) as url:
        configs = {sid: load_config(_config_for(sid, url, tmp_path)) for sid in world.stores}
        checked = 0
        for _ in range(8):
            clock.tick()
            for sid, store in world.stores.items():
                if not store.marketplace_up():
                    continue
                result = run_pipeline(configs[sid], env=env)
                found = sorted({d.sku for d in result.comparison.discrepancies})
                assert found == store.broken_skus(), (sid, store.tick, store.problems)
                checked += 1
        assert checked >= 20


def test_demo_server_status_auth_and_outage(tmp_path):
    clock = FakeClock()
    world = DemoWorld(clock=clock)
    gadgets = world.stores["gadgets"]
    with serve_in_background(create_demo_app(KEY, TOKEN, world)) as url:
        status = httpx.get(f"{url}/status").json()
        assert [s["id"] for s in status] == ["alpine", "kitchen", "gadgets"]
        assert KEY not in str(status) and TOKEN not in str(status)
        assert httpx.get(f"{url}/alpine/shop/products").status_code == 401
        page = httpx.get(f"{url}/alpine/market/api/v1/items?limit=4",
                         headers={"Authorization": f"Bearer {TOKEN}"}).json()
        assert page["links"]["next"].startswith(f"{url}/alpine/market/api/v1/items?")
        while gadgets.marketplace_up():
            clock.tick()
        down = httpx.get(f"{url}/gadgets/market/api/v1/items",
                         headers={"Authorization": f"Bearer {TOKEN}"})
        assert down.status_code == 503


def test_demo_connections_are_added_once(tmp_path):
    store = Store(tmp_path / "db.sqlite")
    service = MonitorService(store)
    try:
        added = add_demo_connections(service, DEMO_DIR, interval_minutes=1)
        assert [i.id for i in added] == ["demo-alpine", "demo-kitchen", "demo-gadgets"]
        assert added[0].name == "Alpine Trail Shop → Peakline Market"
        assert {i.source_platform for i in added} == {"demo_shop"}
        assert add_demo_connections(service, DEMO_DIR, interval_minutes=1) == []
        assert len(store.list_integrations()) == 3
    finally:
        service.shutdown(wait=False)
        store.close()


@pytest.mark.parametrize("spec", DEMO_STORES, ids=lambda s: s.id)
def test_demo_yaml_matches_its_store(spec):
    config = load_config(DEMO_DIR / spec.config_file)
    assert str(config.source.base_url).rstrip("/") == f"http://127.0.0.1:8003/{spec.id}/shop"
    assert str(config.destination.base_url).rstrip("/").endswith(f"/{spec.id}/market")
    assert config.source.auth.token_env == "SOURCE_API_KEY"


def test_mocks_command_rejects_too_fast_changes(capsys):
    assert mocks_main(["demo", "--change-seconds", "0.5"]) == 2
    assert "at least 1" in capsys.readouterr().err


def test_serve_demo_output_prints_on_a_windows_console(tmp_path, monkeypatch):
    """`serve --demo` prints each new connection; that must work on a cp1252 console."""
    import io
    import sys

    import uvicorn

    from datasentinel.__main__ import _serve

    monkeypatch.chdir(DEMO_DIR.parent.parent)
    console = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", console)
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: None)
    assert _serve(DEMO_DIR / "alpine.yaml", tmp_path, "127.0.0.1", 0, 1, False, True) == 0
    console.seek(0)
    assert "Added demo connection: Kitchen Corner -> Hearth & Home Market" in console.read()
