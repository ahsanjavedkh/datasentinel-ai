"""Drifting demo stores: shops and marketplaces whose data changes while they run.

The fixed mock APIs (ports 8001/8002) always serve the same 12 defects, which is
right for tests but makes a dull live dashboard. Here every demo store is a pair
(a shop and the marketplace it syncs to) that changes on a timer:

* the shop sells stock, restocks and changes prices, and a healthy sync copies
  that to the marketplace;
* now and then the sync breaks for one product (a wrong price, stale stock, a
  missing listing, ...), and broken products get repaired again later;
* one store also has short marketplace outages (HTTP 503).

Everything is driven by a seeded random generator and an injectable clock, so
the same seed gives the same story, and tests can step time by hand. The data
is made up; the store names are invented for the demo.

Both sides keep the schemas of the fixed mock APIs, so the same YAML mapping
works: only the base URLs differ (see config/demo/*.yaml).
"""

from __future__ import annotations

import copy
import random
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from fastapi import FastAPI
from fastapi.responses import RedirectResponse

from datasentinel import __version__
from datasentinel.mock_apis.data import Product, _to_destination
from datasentinel.mock_apis.destination_api import create_destination_app
from datasentinel.mock_apis.source_api import create_source_app

DEFAULT_TICK_SECONDS = 60.0
MAX_CATCH_UP_TICKS = 30  # after a long sleep, replay at most this many changes


@dataclass(frozen=True)
class StoreSpec:
    """One demo store: a shop, the marketplace it syncs to, and how unreliable it is."""

    id: str
    shop: str
    marketplace: str
    sku_prefix: str
    seed: int
    products: tuple[tuple[str, str, str, tuple[str, ...]], ...]  # name, brand, category, variants
    new_problem_chance: float  # per tick
    repair_chance: float       # per tick, for each broken product
    max_problems: int
    outage_chance: float = 0.0  # per tick: marketplace answers 503 for 1-2 ticks

    @property
    def config_file(self) -> str:
        return f"{self.id}.yaml"


DEMO_STORES: tuple[StoreSpec, ...] = (
    StoreSpec(
        id="alpine", shop="Alpine Trail Shop", marketplace="Peakline Market",
        sku_prefix="ALP", seed=11, new_problem_chance=0.3, repair_chance=0.5, max_problems=3,
        products=(
            ("Trekking Poles", "SummitWay", "Outdoor/Hiking", ()),
            ("Down Jacket", "NordFeld", "Clothing/Jackets", ("S", "M", "L")),
            ("Camping Stove", "FlameRidge", "Outdoor/Camping", ()),
            ("Sleeping Bag", "NordFeld", "Outdoor/Camping", ()),
            ("Trail Runners", "SummitWay", "Footwear/Trail", ("41", "42", "43")),
            ("Head Torch", "Lumen Peak", "Outdoor/Lighting", ()),
            ("Dry Bag 20L", "RiverPack", "Bags/Outdoor", ()),
            ("Merino Socks", "NordFeld", "Clothing/Socks", ("S/M", "L/XL")),
            ("Water Filter", "ClearFlow", "Outdoor/Camping", ()),
            ("Compass", "SummitWay", "Outdoor/Navigation", ()),
        ),
    ),
    StoreSpec(
        id="kitchen", shop="Kitchen Corner", marketplace="Hearth & Home Market",
        sku_prefix="KIT", seed=23, new_problem_chance=0.55, repair_chance=0.35, max_problems=5,
        products=(
            ("Chef Knife 20cm", "Kanto", "Kitchen/Knives", ()),
            ("Dutch Oven", "IronHearth", "Kitchen/Cookware", ("Red", "Blue")),
            ("Espresso Machine", "Caffora", "Kitchen/Appliances", ()),
            ("Cutting Board", "Oakline", "Kitchen/Tools", ()),
            ("Stand Mixer", "Caffora", "Kitchen/Appliances", ("White", "Black")),
            ("Spice Rack", "Oakline", "Kitchen/Storage", ()),
            ("Non-stick Pan 28cm", "IronHearth", "Kitchen/Cookware", ()),
            ("Glass Jars (6)", "Clearwell", "Kitchen/Storage", ()),
            ("Kettle", "Caffora", "Kitchen/Appliances", ()),
            ("Apron", "Oakline", "Kitchen/Textiles", ("One size",)),
            ("Salad Spinner", "Clearwell", "Kitchen/Tools", ()),
        ),
    ),
    StoreSpec(
        id="gadgets", shop="Gadget Hub", marketplace="Circuit Square",
        sku_prefix="GAD", seed=37, new_problem_chance=0.75, repair_chance=0.25, max_problems=7,
        outage_chance=0.08,
        products=(
            ("USB-C Charger 65W", "Voltix", "Electronics/Chargers", ()),
            ("Noise-cancelling Earbuds", "Auralis", "Electronics/Audio", ("Black", "White")),
            ("Portable SSD 1TB", "Datacore", "Electronics/Storage", ()),
            ("Webcam 1080p", "Optiq", "Electronics/Video", ()),
            ("Wireless Mouse", "Voltix", "Electronics/Accessories", ("Grey", "Black")),
            ("Smart Plug", "Homelink", "Electronics/Smart Home", ()),
            ("Power Bank 20000", "Voltix", "Electronics/Chargers", ()),
            ("Tablet Stand", "Optiq", "Electronics/Accessories", ()),
            ("Bluetooth Tracker", "Homelink", "Electronics/Smart Home", ("1-pack", "4-pack")),
            ("HDMI Cable 2m", "Datacore", "Electronics/Cables", ()),
            ("Mechanical Keypad", "Auralis", "Electronics/Accessories", ()),
            ("Monitor Light Bar", "Optiq", "Electronics/Lighting", ()),
        ),
    ),
)

# What can go wrong in a sync, and how serious it looks under the example rules.
PROBLEMS: tuple[str, ...] = (
    "wrong_price",       # price off by 10-25%           -> critical
    "price_drift",       # price off by about 2%          -> medium
    "stale_stock",       # stock not updated              -> high
    "shows_sold_out",    # marketplace shows 0 in stock   -> critical
    "variant_sold_out",  # one variant shows 0            -> critical
    "missing_listing",   # product not on the marketplace -> high
    "missing_variant",   # one variant not listed         -> high
    "wrong_category",    # filed under another category   -> medium
    "brand_spelling",    # brand written differently      -> low
)


@dataclass
class Problem:
    """One product the sync currently gets wrong."""

    kind: str
    sku: str
    value: Any = None
    variant: str | None = None
    since_tick: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "sku": self.sku, "variant": self.variant,
                "since_tick": self.since_tick}


def _price(rng: random.Random) -> float:
    return round(rng.choice((9, 15, 19, 25, 35, 49, 59, 79, 99, 129, 149, 199)) - 0.01, 2)


@dataclass
class DriftingStore:
    """The live state of one demo store. All methods are thread-safe."""

    spec: StoreSpec
    tick_seconds: float = DEFAULT_TICK_SECONDS
    clock: Callable[[], float] = time.monotonic
    warm_up_ticks: int = 3
    tick: int = 0
    problems: dict[str, Problem] = field(default_factory=dict)
    outage_until: int = -1

    def __post_init__(self) -> None:
        self._rng = random.Random(self.spec.seed)  # noqa: S311 - demo data, not security
        self._lock = threading.Lock()
        self._categories = sorted({c for _, _, c, _ in self.spec.products})
        self.catalogue: list[Product] = [self._new_product(i, p)
                                         for i, p in enumerate(self.spec.products, start=1)]
        for _ in range(self.warm_up_ticks):
            self._step()
        self._next_change = self.clock() + self.tick_seconds

    # -- building ----------------------------------------------------------
    def _new_product(self, n: int, spec: tuple[str, str, str, tuple[str, ...]]) -> Product:
        name, brand, category, variant_names = spec
        sku = f"{self.spec.sku_prefix}-{2000 + n}"
        price = _price(self._rng)
        variants = [{"sku": f"{sku}-{v.replace('/', '').replace(' ', '').upper()}",
                     "attributes": {"option": v}, "price": price,
                     "stock": self._rng.randint(2, 15)} for v in variant_names]
        stock = (sum(v["stock"] for v in variants) if variants
                 else self._rng.randint(3, 60))
        return {"sku": sku, "name": name, "price": price, "currency": "EUR", "stock": stock,
                "brand": brand, "category": category, "variants": variants}

    # -- time ----------------------------------------------------------------
    def advance(self) -> None:
        """Apply every change that is due by now."""
        with self._lock:
            now = self.clock()
            steps = 0
            while now >= self._next_change:
                if steps >= MAX_CATCH_UP_TICKS:
                    self._next_change = now + self.tick_seconds
                    break
                self._step()
                self._next_change += self.tick_seconds
                steps += 1

    def _step(self) -> None:
        rng = self._rng
        self.tick += 1
        self._shop_activity(rng)
        for sku in sorted(self.problems):
            if rng.random() < self.spec.repair_chance:
                del self.problems[sku]
        room = len(self.problems) < self.spec.max_problems
        if room and rng.random() < self.spec.new_problem_chance:
            self._break_something(rng)
        if self.spec.outage_chance and self.tick > self.outage_until \
                and rng.random() < self.spec.outage_chance:
            self.outage_until = self.tick + rng.randint(0, 1)

    def _shop_activity(self, rng: random.Random) -> None:
        """Sales, restocks and price changes in the shop (copied over by a healthy sync)."""
        for product in rng.sample(self.catalogue, k=min(3, len(self.catalogue))):
            roll = rng.random()
            if roll < 0.7:  # a sale
                target = rng.choice(product["variants"]) if product["variants"] else product
                target["stock"] = max(0, target["stock"] - rng.randint(1, 3))
            elif roll < 0.85:  # a delivery
                target = rng.choice(product["variants"]) if product["variants"] else product
                target["stock"] += rng.randint(10, 30)
            else:  # a new price
                new = round(product["price"] * rng.choice((0.9, 0.95, 1.05, 1.1)), 2)
                product["price"] = new
                for variant in product["variants"]:
                    variant["price"] = new
            if product["variants"]:
                product["stock"] = sum(v["stock"] for v in product["variants"])

    def _break_something(self, rng: random.Random) -> None:
        healthy = [p for p in self.catalogue if p["sku"] not in self.problems]
        if not healthy:
            return
        product = rng.choice(healthy)
        kinds = [k for k in PROBLEMS if self._possible(k, product)]
        kind = rng.choice(kinds)
        problem = Problem(kind, product["sku"], since_tick=self.tick)
        if kind == "wrong_price":
            problem.value = round(product["price"] * rng.choice((0.8, 1.12, 1.25)), 2)
        elif kind == "price_drift":
            problem.value = round(product["price"] * 1.02, 2)
        elif kind == "stale_stock":
            problem.value = product["stock"] + rng.choice((-2, 4, 8, 15))
        elif kind in ("variant_sold_out", "missing_variant"):
            choices = [v for v in product["variants"]
                       if kind == "missing_variant" or v["stock"] > 0]
            problem.variant = rng.choice(choices)["sku"]
        elif kind == "wrong_category":
            problem.value = rng.choice([c for c in self._categories if c != product["category"]])
        elif kind == "brand_spelling":
            problem.value = product["brand"].upper()
        self.problems[product["sku"]] = problem

    def _possible(self, kind: str, product: Product) -> bool:
        if kind == "shows_sold_out":
            return product["stock"] > 0
        if kind == "stale_stock":
            return product["stock"] > 2
        if kind == "variant_sold_out":
            return any(v["stock"] > 0 for v in product["variants"])
        if kind == "missing_variant":
            return len(product["variants"]) >= 2
        if kind == "wrong_category":
            return len(self._categories) > 1
        if kind == "brand_spelling":
            return product["brand"].upper() != product["brand"]
        return True

    # -- what each side serves -------------------------------------------------
    def source_products(self) -> list[Product]:
        self.advance()
        with self._lock:
            return copy.deepcopy(self.catalogue)

    def destination_items(self) -> list[Product]:
        self.advance()
        with self._lock:
            items = []
            for product in self.catalogue:
                problem = self.problems.get(product["sku"])
                if problem and problem.kind == "missing_listing":
                    continue
                item = _to_destination(product)
                if problem:
                    _apply(problem, item)
                items.append(item)
            return items

    def marketplace_up(self) -> bool:
        self.advance()
        with self._lock:
            return self.tick > self.outage_until

    def broken_skus(self) -> list[str]:
        """SKUs whose data currently differs between the two sides (the ground truth)."""
        self.advance()
        with self._lock:
            by_sku = {p["sku"]: p for p in self.catalogue}
            return sorted(sku for sku, problem in self.problems.items()
                          if _visible(problem, by_sku[sku]))

    def status(self) -> dict[str, Any]:
        broken = set(self.broken_skus())
        with self._lock:
            return {
                "id": self.spec.id, "shop": self.spec.shop,
                "marketplace": self.spec.marketplace, "tick": self.tick,
                "seconds_per_change": self.tick_seconds,
                "marketplace_up": self.tick > self.outage_until,
                "products": len(self.catalogue),
                "problems": [p.to_dict() for sku, p in sorted(self.problems.items())
                             if sku in broken],
            }


def _money(value: float) -> str:
    return f"{value:.2f}"


def _apply(problem: Problem, item: Product) -> None:
    kind = problem.kind
    if kind in ("wrong_price", "price_drift"):
        item["pricing"]["amount"] = _money(problem.value)
        for option in item["options"]:
            option["pricing"]["amount"] = _money(problem.value)
    elif kind == "stale_stock":
        item["inventory"]["quantity"] = max(0, problem.value)
    elif kind == "shows_sold_out":
        item["inventory"]["quantity"] = 0
        for option in item["options"]:
            option["inventory"]["quantity"] = 0
    elif kind == "variant_sold_out":
        for option in item["options"]:
            if option["option_code"] == problem.variant:
                option["inventory"]["quantity"] = 0
    elif kind == "missing_variant":
        item["options"] = [o for o in item["options"] if o["option_code"] != problem.variant]
    elif kind == "wrong_category":
        item["category_path"] = problem.value.replace("/", " > ")
    elif kind == "brand_spelling":
        item["manufacturer"] = problem.value


def _visible(problem: Problem, product: Product) -> bool:
    """False when later shop changes happen to make the wrong value right again."""
    kind = problem.kind
    if kind in ("wrong_price", "price_drift"):
        return _money(problem.value) != _money(product["price"])
    if kind == "stale_stock":
        return max(0, problem.value) != product["stock"]
    if kind == "shows_sold_out":
        return product["stock"] > 0 or any(v["stock"] > 0 for v in product["variants"])
    if kind == "variant_sold_out":
        return any(v["sku"] == problem.variant and v["stock"] > 0 for v in product["variants"])
    return True


class DemoWorld:
    """All demo stores together."""

    def __init__(self, specs: tuple[StoreSpec, ...] = DEMO_STORES, *,
                 tick_seconds: float = DEFAULT_TICK_SECONDS,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.stores = {s.id: DriftingStore(s, tick_seconds=tick_seconds, clock=clock)
                       for s in specs}

    def status(self) -> list[dict[str, Any]]:
        return [store.status() for store in self.stores.values()]


def create_demo_app(api_key: str, bearer_token: str, world: DemoWorld) -> FastAPI:
    """One server for every demo store.

    /<store>/shop/products       the shop (same API as the source mock, X-API-Key)
    /<store>/market/api/v1/items the marketplace (same API as the destination mock, Bearer)
    /status                      what is broken right now (no secrets; demo data only)
    """
    app = FastAPI(title="DataSentinel Drifting Demo Stores", version=__version__)

    @app.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse("/status")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "demo-stores"}

    @app.get("/status")
    def status() -> list[dict[str, Any]]:
        return world.status()

    for store in world.stores.values():
        app.mount(f"/{store.spec.id}/shop", create_source_app(
            api_key, products=store.source_products, title=f"{store.spec.shop} (demo)"))
        app.mount(f"/{store.spec.id}/market", create_destination_app(
            bearer_token, items=store.destination_items, available=store.marketplace_up,
            title=f"{store.spec.marketplace} (demo)"))
    return app
