"""The example YAML mapping applied to the mock seed data.

Proves the mapping is *correct*: every product without an injected defect
maps to identical canonical values on both sides, while every injected
defect is still visible after mapping (nothing is normalised away).
"""

from collections import Counter
from decimal import Decimal

import pytest

from datasentinel.config.loader import load_config
from datasentinel.mapping.engine import FieldMapper
from datasentinel.mapping.types import FieldStatus as S
from datasentinel.mock_apis.data import SCENARIOS, destination_items, source_products

DEFECT_SKUS = {s.sku for s in SCENARIOS}


@pytest.fixture(scope="module")
def mapped():
    from pathlib import Path

    config = load_config(Path(__file__).parent.parent / "config" / "datasentinel.example.yaml")
    src = FieldMapper(config.mapping.source).map_records("source_shop", source_products())
    dst = FieldMapper(config.mapping.destination).map_records("marketplace", destination_items())
    return src, dst


def _by_sku(result):
    out = {}
    for p in result.products:
        out.setdefault(p.sku, p)
    return out


def _values(product):
    fields = {k: v.value for k, v in product.fields.items()}
    variants = {v.sku: {k: f.value for k, f in v.fields.items()} for v in product.variants}
    return fields, variants


def test_everything_is_mappable(mapped):
    src, dst = mapped
    assert (len(src.products), len(src.unmappable)) == (12, 0)
    assert (len(dst.products), len(dst.unmappable)) == (13, 0)


def test_source_is_clean(mapped):
    src, _ = mapped
    for p in src.products:
        assert p.field_issues() == [], p.sku
        assert not p.sku_was_normalised
        assert p.variant_issues == ()


def test_products_without_defects_map_identically(mapped):
    src, dst = map(_by_sku, mapped)
    clean = set(src) - DEFECT_SKUS
    assert clean == {"SKU-1007"}  # the designated control product
    for sku in clean:
        assert _values(src[sku]) == _values(dst[sku]), sku


def test_unaffected_fields_of_defective_products_still_match(mapped):
    """e.g. SKU-1002 has a wrong price, but name/stock/brand/category must match."""
    src, dst = map(_by_sku, mapped)
    for sku, broken in {"SKU-1002": "price", "SKU-1004": "stock",
                        "SKU-1005": "brand", "SKU-1006": "category"}.items():
        s_fields, _ = _values(src[sku])
        d_fields, _ = _values(dst[sku])
        differing = {k for k in s_fields if s_fields[k] != d_fields[k]}
        assert differing == {broken}, sku


def test_category_separator_normalised(mapped):
    src, dst = map(_by_sku, mapped)
    assert src["SKU-1001"].fields["category"].value == "Electronics > Audio"
    assert dst["SKU-1001"].fields["category"].value == "Electronics > Audio"


def test_price_string_and_number_map_to_equal_decimals(mapped):
    src, dst = map(_by_sku, mapped)
    assert src["SKU-1003"].fields["price"].value == dst["SKU-1003"].fields["price"].value \
        == Decimal("120.00")


def test_injected_defects_remain_visible(mapped):
    src, dst = map(_by_sku, mapped)
    assert dst["SKU-1008"].fields["price"].status is S.NULL
    stock = dst["SKU-1009"].fields["stock"]
    assert stock.status is S.TYPE_MISMATCH and stock.value == 100 and stock.raw == "100"
    assert dst["SKU-1012"].sku == "SKU-1012" and dst["SKU-1012"].raw_sku == "SKU-1012 "
    assert dst["SKU-1005"].fields["brand"].value == "Brew Master"   # not normalised away
    assert "SKU-1010" not in dst
    assert "SKU-9999" in dst and "SKU-9999" not in src
    assert [v.sku for v in dst["SKU-1003"].variants] == ["SKU-1003-42", "SKU-1003-43"]
    assert dst["SKU-1001"].variants[1].fields["stock"].value == 0


def test_duplicate_sku_survives_mapping(mapped):
    _, dst = mapped
    counts = Counter(p.sku for p in dst.products)
    assert counts["SKU-1011"] == 2
    prices = [p.fields["price"].value for p in dst.products if p.sku == "SKU-1011"]
    assert prices == [Decimal("15.00"), Decimal("12.00")]
