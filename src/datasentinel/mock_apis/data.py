"""Seed data for the mock APIs, with deliberately injected discrepancies.

SOURCE_PRODUCTS is the "truth" (for example a shop or PIM system).
destination_items() is what a marketplace returns after a buggy sync: a
different schema (which the Phase 4 mapping engine must translate) plus the
defects listed in SCENARIOS. Later phases use SCENARIOS as ground truth.
"""

from __future__ import annotations

import copy
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

Product = dict[str, Any]


def _variant(sku: str, attributes: dict[str, str], price: float, stock: int) -> Product:
    return {"sku": sku, "attributes": attributes, "price": price, "stock": stock}


def _product(
    sku: str,
    name: str,
    price: float,
    stock: int,
    brand: str,
    category: str,
    variants: list[Product] | None = None,
) -> Product:
    return {
        "sku": sku,
        "name": name,
        "price": price,
        "currency": "EUR",
        "stock": stock,
        "brand": brand,
        "category": category,
        "variants": variants or [],
    }


SOURCE_PRODUCTS: tuple[Product, ...] = (
    _product(
        "SKU-1001", "Wireless Headphones", 199.99, 25, "Sonora", "Electronics/Audio",
        [
            _variant("SKU-1001-BLK", {"color": "Black"}, 199.99, 10),
            _variant("SKU-1001-WHT", {"color": "White"}, 199.99, 15),
        ],
    ),
    _product("SKU-1002", "Bluetooth Speaker", 89.50, 40, "Sonora", "Electronics/Audio"),
    _product(
        "SKU-1003", "Running Shoes", 120.00, 15, "Stridex", "Footwear/Running",
        [
            _variant("SKU-1003-42", {"size": "42"}, 120.00, 5),
            _variant("SKU-1003-43", {"size": "43"}, 120.00, 6),
            _variant("SKU-1003-44", {"size": "44"}, 120.00, 4),
        ],
    ),
    _product("SKU-1004", "Yoga Mat", 35.00, 60, "FlexiFit", "Sports/Fitness"),
    _product("SKU-1005", "Coffee Grinder", 64.99, 12, "BrewMaster", "Home/Kitchen"),
    _product("SKU-1006", "Desk Lamp", 42.00, 30, "Lumina", "Home/Lighting"),
    _product(
        "SKU-1007", "Hiking Backpack", 75.00, 22, "TrailCo", "Bags/Outdoor",
        [
            _variant("SKU-1007-GRN", {"color": "Green"}, 75.00, 12),
            _variant("SKU-1007-GRY", {"color": "Grey"}, 75.00, 10),
        ],
    ),
    _product("SKU-1008", "Smartwatch", 249.00, 8, "Chronix", "Electronics/Wearables"),
    _product("SKU-1009", "Water Bottle", 18.99, 100, "TrailCo", "Sports/Outdoor"),
    _product("SKU-1010", "Mechanical Keyboard", 129.00, 18, "KeyForge", "Electronics/Accessories"),
    _product("SKU-1011", "Phone Case", 15.00, 200, "Shieldo", "Electronics/Accessories"),
    _product("SKU-1012", "Cast Iron Pan", 49.95, 0, "BrewMaster", "Home/Kitchen"),
)


@dataclass(frozen=True)
class Scenario:
    """One discrepancy deliberately injected into the destination data."""

    sku: str
    kind: str
    detail: str


SCENARIOS: tuple[Scenario, ...] = (
    Scenario("SKU-1001", "variant_stock_mismatch", "variant SKU-1001-WHT stock 15 -> 0"),
    Scenario("SKU-1002", "price_mismatch", "price 89.50 -> 98.50 (digit swap)"),
    Scenario("SKU-1003", "missing_variant", "variant SKU-1003-44 missing"),
    Scenario("SKU-1004", "stock_mismatch", "stock 60 -> 6"),
    Scenario("SKU-1005", "brand_mismatch", "brand 'BrewMaster' -> 'Brew Master'"),
    Scenario("SKU-1006", "category_mismatch", "category Home/Lighting -> Home > Furniture"),
    Scenario("SKU-1008", "null_value", "price is null"),
    Scenario("SKU-1009", "type_mismatch", "stock is the string '100' instead of an integer"),
    Scenario("SKU-1010", "missing_in_destination", "product not present in destination"),
    Scenario("SKU-1011", "duplicate_sku", "listed twice; second copy has price 12.00"),
    Scenario("SKU-1012", "sku_format_mismatch", "product_code has trailing whitespace"),
    Scenario("SKU-9999", "unexpected_in_destination", "exists only in destination"),
)

# Products that are expected to compare clean (control group).
CLEAN_SKUS: tuple[str, ...] = ("SKU-1007",)


def _money(value: float) -> str:
    return f"{value:.2f}"


def _to_destination(p: Product) -> Product:
    """Translate a source product into the marketplace's schema, with no defects."""
    return {
        "product_code": p["sku"],
        "title": p["name"],
        "pricing": {"amount": _money(p["price"]), "currency": p["currency"]},
        "inventory": {"quantity": p["stock"]},
        "manufacturer": p["brand"],
        "category_path": p["category"].replace("/", " > "),
        "options": [
            {
                "option_code": v["sku"],
                "attributes": dict(v["attributes"]),
                "pricing": {"amount": _money(v["price"]), "currency": p["currency"]},
                "inventory": {"quantity": v["stock"]},
            }
            for v in p["variants"]
        ],
    }


# Every defect that can be injected, by scenario kind (see SCENARIOS).
DEFECTS: tuple[str, ...] = tuple(s.kind for s in SCENARIOS)


def resolve_defects(defects: Iterable[str] | None) -> frozenset[str]:
    """None means all defects; unknown names are rejected."""
    if defects is None:
        return frozenset(DEFECTS)
    chosen = frozenset(defects)
    unknown = sorted(chosen - set(DEFECTS))
    if unknown:
        raise ValueError(f"unknown defect(s) {unknown}; choose from {list(DEFECTS)}")
    return chosen


def _build_destination(defects: frozenset[str]) -> list[Product]:
    items = {p["sku"]: _to_destination(p) for p in SOURCE_PRODUCTS}
    on = defects.__contains__

    if on("variant_stock_mismatch"):
        items["SKU-1001"]["options"][1]["inventory"]["quantity"] = 0
    if on("price_mismatch"):
        items["SKU-1002"]["pricing"]["amount"] = "98.50"
    if on("missing_variant"):
        items["SKU-1003"]["options"] = items["SKU-1003"]["options"][:2]
    if on("stock_mismatch"):
        items["SKU-1004"]["inventory"]["quantity"] = 6
    if on("brand_mismatch"):
        items["SKU-1005"]["manufacturer"] = "Brew Master"
    if on("category_mismatch"):
        items["SKU-1006"]["category_path"] = "Home > Furniture"
    if on("null_value"):
        items["SKU-1008"]["pricing"]["amount"] = None
    if on("type_mismatch"):
        items["SKU-1009"]["inventory"]["quantity"] = "100"
    if on("missing_in_destination"):
        del items["SKU-1010"]
    if on("sku_format_mismatch"):
        items["SKU-1012"]["product_code"] = "SKU-1012 "

    ordered = list(items.values())

    if on("duplicate_sku"):
        duplicate = copy.deepcopy(items["SKU-1011"])
        duplicate["pricing"]["amount"] = "12.00"
        ordered.append(duplicate)

    if on("unexpected_in_destination"):
        ordered.append(
            {
                "product_code": "SKU-9999",
                "title": "Gift Card",
                "pricing": {"amount": "25.00", "currency": "EUR"},
                "inventory": {"quantity": 999},
                "manufacturer": "Marketplace",
                "category_path": "Gift Cards",
                "options": [],
            }
        )
    return ordered


_DESTINATION_ITEMS: tuple[Product, ...] = tuple(_build_destination(frozenset(DEFECTS)))


def source_products() -> list[Product]:
    """Fresh, independent copy of the source catalogue."""
    return copy.deepcopy(list(SOURCE_PRODUCTS))


def destination_items(defects: Iterable[str] | None = None) -> list[Product]:
    """Fresh, independent copy of the destination catalogue.

    `defects=None` injects every defect in SCENARIOS (the seed data); pass a subset
    of DEFECTS to inject only those, or an empty list for a perfectly synced copy.
    """
    if defects is None:
        return copy.deepcopy(list(_DESTINATION_ITEMS))
    return _build_destination(resolve_defects(defects))
