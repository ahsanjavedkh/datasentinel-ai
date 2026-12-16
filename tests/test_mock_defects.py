import pytest

from datasentinel.mock_apis.__main__ import _parse_defects
from datasentinel.mock_apis.__main__ import main as mocks_main
from datasentinel.mock_apis.data import (
    DEFECTS,
    SCENARIOS,
    SOURCE_PRODUCTS,
    destination_items,
    resolve_defects,
)


def test_one_defect_per_scenario():
    assert DEFECTS == tuple(s.kind for s in SCENARIOS)
    assert len(set(DEFECTS)) == len(DEFECTS) == 12


def test_default_is_the_full_seed():
    assert destination_items() == destination_items(DEFECTS)
    assert len(destination_items()) == 13


def test_no_defects_is_a_perfect_copy():
    clean = destination_items([])
    assert [i["product_code"] for i in clean] == [p["sku"] for p in SOURCE_PRODUCTS]
    for item, product in zip(clean, SOURCE_PRODUCTS, strict=True):
        assert item["pricing"]["amount"] == f"{product['price']:.2f}"
        assert item["inventory"]["quantity"] == product["stock"]
        assert item["manufacturer"] == product["brand"]
        assert len(item["options"]) == len(product["variants"])


@pytest.mark.parametrize("defect", DEFECTS)
def test_each_defect_changes_the_data_on_its_own(defect):
    assert destination_items([defect]) != destination_items([])


def test_unknown_defect_rejected():
    with pytest.raises(ValueError, match="unknown defect"):
        resolve_defects(["price_mismatch", "teleport"])


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("all", frozenset(DEFECTS)),
        ("NONE", frozenset()),
        ("price_mismatch, brand_mismatch", frozenset({"price_mismatch", "brand_mismatch"})),
    ],
)
def test_runner_defects_option(value, expected):
    assert _parse_defects(value) == expected


def test_runner_rejects_unknown_defects(capsys):
    assert mocks_main(["--defects", "bogus"]) == 2
    assert "unknown defect" in capsys.readouterr().err
