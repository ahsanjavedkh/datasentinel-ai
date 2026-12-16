"""The seed data must actually contain every discrepancy SCENARIOS promises."""

from collections import Counter

import pytest

from datasentinel.mock_apis.data import (
    CLEAN_SKUS,
    SCENARIOS,
    destination_items,
    source_products,
)


@pytest.fixture
def src():
    return {p["sku"]: p for p in source_products()}


@pytest.fixture
def dst():
    # first occurrence per stripped code
    out = {}
    for item in destination_items():
        out.setdefault(item["product_code"].strip(), item)
    return out


def test_source_skus_unique_and_well_formed(src):
    skus = [p["sku"] for p in source_products()]
    assert len(skus) == len(set(skus)) == 12
    for p in src.values():
        assert isinstance(p["price"], float)
        assert isinstance(p["stock"], int)


def test_every_scenario_sku_is_known(src, dst):
    for s in SCENARIOS:
        assert s.sku in src or s.sku in dst, s


def test_scenario_kinds_unique():
    kinds = [s.kind for s in SCENARIOS]
    assert len(kinds) == len(set(kinds))


def test_clean_products_match_exactly(src, dst):
    for sku in CLEAN_SKUS:
        s, d = src[sku], dst[sku]
        assert d["product_code"] == s["sku"]
        assert d["pricing"]["amount"] == f"{s['price']:.2f}"
        assert d["inventory"]["quantity"] == s["stock"]
        assert d["manufacturer"] == s["brand"]
        assert d["category_path"] == s["category"].replace("/", " > ")
        assert [o["option_code"] for o in d["options"]] == [v["sku"] for v in s["variants"]]


def test_injected_discrepancies_present(src, dst):
    assert dst["SKU-1001"]["options"][1]["inventory"]["quantity"] != \
        src["SKU-1001"]["variants"][1]["stock"]
    assert dst["SKU-1002"]["pricing"]["amount"] == "98.50"
    assert len(dst["SKU-1003"]["options"]) == len(src["SKU-1003"]["variants"]) - 1
    assert dst["SKU-1004"]["inventory"]["quantity"] == 6
    assert dst["SKU-1005"]["manufacturer"] != src["SKU-1005"]["brand"]
    assert dst["SKU-1006"]["category_path"] == "Home > Furniture"
    assert dst["SKU-1008"]["pricing"]["amount"] is None
    assert dst["SKU-1009"]["inventory"]["quantity"] == "100"
    assert "SKU-1010" not in dst
    assert dst["SKU-1012"]["product_code"] == "SKU-1012 "
    assert "SKU-9999" in dst and "SKU-9999" not in src


def test_duplicate_sku_in_destination():
    counts = Counter(i["product_code"] for i in destination_items())
    assert counts["SKU-1011"] == 2
    assert [c for c, n in counts.items() if n > 1] == ["SKU-1011"]


def test_zero_stock_is_not_null(src, dst):
    assert src["SKU-1012"]["stock"] == 0
    assert dst["SKU-1012"]["inventory"]["quantity"] == 0


def test_accessors_return_independent_copies():
    a = source_products()
    a[0]["price"] = -1
    assert source_products()[0]["price"] != -1
    b = destination_items()
    b[0]["pricing"]["amount"] = "0"
    assert destination_items()[0]["pricing"]["amount"] != "0"
