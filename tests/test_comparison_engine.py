"""Unit tests for the comparison engine, using small hand-written records."""

from decimal import Decimal

import pytest

from datasentinel.comparison import ComparisonEngine, Side
from datasentinel.comparison import DiscrepancyType as T
from datasentinel.config.models import ComparisonConfig, SideMapping
from datasentinel.mapping.engine import FieldMapper

MAPPING = SideMapping.model_validate({
    "match_key": {"path": "sku", "transforms": ["strip", "upper"]},
    "fields": {
        "price": {"path": "price", "type": "decimal"},
        "stock": {"path": "stock", "type": "integer"},
        "brand": {"path": "brand"},
    },
    "variants": {
        "path": "variants",
        "match_key": {"path": "sku", "transforms": ["strip", "upper"]},
        "fields": {"stock": {"path": "stock", "type": "integer"}},
    },
})


def rec(sku="A", price=10.0, stock=5, brand="Acme", variants=None, **extra):
    r = {"sku": sku, "price": price, "stock": stock, "brand": brand,
         "variants": variants if variants is not None else []}
    r.update(extra)
    return r


def compare(src_records, dst_records, **settings):
    mapper = FieldMapper(MAPPING)
    engine = ComparisonEngine(ComparisonConfig(**settings))
    return engine.compare(mapper.map_records("src", src_records),
                          mapper.map_records("dst", dst_records))


def kinds(result):
    return [(d.type, d.sku, d.location) for d in result.discrepancies]


def test_identical_products_are_clean():
    r = compare([rec()], [rec()])
    assert r.discrepancies == ()
    assert r.clean_skus == ("A",)
    assert r.summary()["total_discrepancies"] == 0


def test_missing_and_unexpected_products():
    r = compare([rec("A"), rec("B")], [rec("A"), rec("C")])
    assert kinds(r) == [(T.MISSING_IN_DESTINATION, "B", "-"),
                        (T.UNEXPECTED_IN_DESTINATION, "C", "-")]
    assert r.matched_skus == ("A",)
    assert r.missing_in_destination == ("B",)
    assert r.unexpected_in_destination == ("C",)


@pytest.mark.parametrize(
    ("field", "src_value", "dst_value"),
    [("price", 10.0, 11.0), ("stock", 5, 4), ("brand", "Acme", "ACME")],
)
def test_value_mismatch(field, src_value, dst_value):
    r = compare([rec(**{field: src_value})], [rec(**{field: dst_value})])
    (d,) = r.discrepancies
    assert (d.type, d.field, d.side) == (T.VALUE_MISMATCH, field, Side.BOTH)
    assert d.source_index == 0 and d.destination_index == 0


def test_decimal_compare_is_exact_and_representation_independent():
    assert compare([rec(price=89.5)], [rec(price=89.50)]).discrepancies == ()
    assert len(compare([rec(price=89.5)], [rec(price=89.51)]).discrepancies) == 1


def test_decimal_tolerance():
    r = compare([rec(price=10.00)], [rec(price=10.004)], decimal_tolerance=Decimal("0.01"))
    assert r.discrepancies == ()
    r = compare([rec(price=10.00)], [rec(price=10.02)], decimal_tolerance=Decimal("0.01"))
    assert len(r.discrepancies) == 1


def test_case_insensitive_and_ignored_fields():
    assert compare([rec(brand="Acme")], [rec(brand="ACME")],
                   case_insensitive_fields=("brand",)).discrepancies == ()
    assert compare([rec(brand="Acme")], [rec(brand="Other")],
                   ignore_fields=("brand",)).discrepancies == ()


def test_null_reported_once_not_also_as_mismatch():
    r = compare([rec()], [rec(price=None)])
    assert kinds(r) == [(T.NULL_VALUE, "A", "price")]
    assert r.discrepancies[0].side is Side.DESTINATION


def test_type_mismatch_with_equal_value_is_only_type_mismatch():
    r = compare([rec(stock=5)], [rec(stock="5")])
    assert kinds(r) == [(T.TYPE_MISMATCH, "A", "stock")]


def test_type_mismatch_with_different_value_reports_both():
    r = compare([rec(stock=5)], [rec(stock="7")])
    assert sorted(d.type for d in r.discrepancies) == sorted([T.TYPE_MISMATCH, T.VALUE_MISMATCH])


def test_missing_and_invalid_fields():
    dst = rec(price="abc")  # number expected: wrong JSON type, unreadable
    del dst["brand"]
    r = compare([rec()], [dst])
    assert {(d.type, d.field) for d in r.discrepancies} == {
        (T.TYPE_MISMATCH, "price"), (T.MISSING_FIELD, "brand")}


def test_quality_issues_on_source_side_too():
    r = compare([rec(price=None)], [rec()])
    (d,) = r.discrepancies
    assert d.type is T.NULL_VALUE and d.side is Side.SOURCE and d.source_index == 0


def test_duplicate_in_destination_compared_per_copy():
    r = compare([rec(price=15.0)], [rec(price=15.0), rec("B"), rec(price=12.0)])
    types = [(d.type, d.destination_index) for d in r.discrepancies if d.sku == "A"]
    assert (T.DUPLICATE_SKU, 2) in types
    assert (T.VALUE_MISMATCH, 2) in types          # only the corrupted copy
    assert (T.VALUE_MISMATCH, 0) not in types


def test_duplicate_in_source_reported():
    r = compare([rec(), rec()], [rec()])
    assert [(d.type, d.side) for d in r.discrepancies] == [(T.DUPLICATE_SKU, Side.SOURCE)]


def test_sku_format_mismatch_still_matches():
    r = compare([rec("A")], [rec(" a ")])
    assert kinds(r) == [(T.SKU_FORMAT_MISMATCH, "A", "sku")]
    assert r.discrepancies[0].destination_value == " a "
    assert r.matched_skus == ("A",)


def test_unmappable_records_reported():
    r = compare([rec()], [rec(), {"price": 1}])
    (d,) = r.discrepancies
    assert d.type is T.UNMAPPABLE_RECORD and d.sku is None and d.destination_index == 1


def test_variants_missing_unexpected_and_mismatch():
    src = rec(variants=[{"sku": "A-1", "stock": 1}, {"sku": "A-2", "stock": 2}])
    dst = rec(variants=[{"sku": "A-1", "stock": 9}, {"sku": "A-3", "stock": 3}])
    assert kinds(compare([src], [dst])) == [
        (T.VALUE_MISMATCH, "A", "A-1.stock"),
        (T.MISSING_VARIANT, "A", "A-2"),
        (T.UNEXPECTED_VARIANT, "A", "A-3"),
    ]


def test_variants_can_be_switched_off():
    src = rec(variants=[{"sku": "A-1", "stock": 1}])
    assert compare([src], [rec()], compare_variants=False).discrepancies == ()


def test_variant_structure_problem_not_compared_further():
    dst = rec()
    dst["variants"] = None  # rec() turns variants=None into [], so set it directly
    r = compare([rec(variants=[{"sku": "A-1", "stock": 1}])], [dst])
    assert kinds(r) == [(T.VARIANT_STRUCTURE, "A", "variants")]


def test_variant_field_quality_issue():
    r = compare([rec(variants=[{"sku": "A-1", "stock": 1}])],
                [rec(variants=[{"sku": "A-1", "stock": None}])])
    assert kinds(r) == [(T.NULL_VALUE, "A", "A-1.stock")]


def test_discrepancies_grouped_in_source_order():
    r = compare([rec("B", price=1.0), rec("A", price=1.0)],
                [rec("A", price=2.0), rec("B", price=2.0), rec("Z")])
    assert [d.sku for d in r.discrepancies] == ["B", "A", "Z"]


def test_to_dict_is_json_ready():
    import json

    r = compare([rec(price=10.0)], [rec(price=11.0)])
    data = json.loads(json.dumps(r.to_dict()))
    d = data["discrepancies"][0]
    assert d["source_value"] == "10.0" and d["destination_value"] == "11.0"
    assert data["summary"]["by_type"] == {"value_mismatch": 1}
