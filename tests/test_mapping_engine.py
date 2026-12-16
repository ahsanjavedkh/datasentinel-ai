import json
from decimal import Decimal

import pytest

from datasentinel.config.models import SideMapping
from datasentinel.mapping.engine import FieldMapper
from datasentinel.mapping.types import FieldStatus as S


@pytest.fixture
def mapper():
    return FieldMapper(SideMapping.model_validate({
        "match_key": {"path": "code", "transforms": ["strip", "upper"]},
        "fields": {
            "price": {"path": "pricing.amount", "type": "decimal", "raw_type": "string"},
            "stock": {"path": "qty", "type": "integer"},
            "brand": {"path": "brand"},
            "ean": {"path": "ean", "required": False},
        },
        "variants": {
            "path": "options",
            "match_key": {"path": "code", "transforms": ["strip", "upper"]},
            "fields": {"stock": {"path": "qty", "type": "integer"}},
        },
    }))


def rec(**kw):
    base = {"code": "A-1", "pricing": {"amount": "10.00"}, "qty": 3, "brand": "X", "options": []}
    base.update(kw)
    return base


def test_happy_path(mapper):
    result = mapper.map_records("api", [rec()])
    (p,) = result.products
    assert p.sku == "A-1" and p.key_status is S.OK and not p.sku_was_normalised
    assert p.fields["price"].value == Decimal("10.00")
    assert p.fields["stock"].value == 3
    assert "ean" not in p.fields  # optional and absent -> skipped
    assert p.field_issues() == []


def test_sku_normalised_but_raw_kept(mapper):
    (p,) = mapper.map_records("api", [rec(code="  a-1 ")]).products
    assert p.sku == "A-1"
    assert p.raw_sku == "  a-1 "
    assert p.sku_was_normalised


def test_numeric_sku_is_matchable_but_flagged(mapper):
    (p,) = mapper.map_records("api", [rec(code=1001)]).products
    assert p.sku == "1001" and p.key_status is S.TYPE_MISMATCH


@pytest.mark.parametrize(
    ("record", "reason"),
    [
        ({"qty": 1}, "not found"),
        ({"code": None}, "is null"),
        ({"code": "   "}, "is empty"),
        ({"code": ["A"]}, "not a string"),
        ("not-a-dict", "record is string"),
    ],
)
def test_unmappable_records_reported_not_dropped(mapper, record, reason):
    result = mapper.map_records("api", [rec(), record])
    assert len(result.products) == 1
    (u,) = result.unmappable
    assert u.index == 1 and reason in u.reason


def test_field_statuses(mapper):
    record = rec(qty="7", brand=None)
    del record["pricing"]
    (p,) = mapper.map_records("api", [record]).products
    assert p.fields["price"].status is S.MISSING
    assert p.fields["stock"].status is S.TYPE_MISMATCH and p.fields["stock"].value == 7
    assert p.fields["brand"].status is S.NULL
    assert {n for n, _ in p.field_issues()} == {"price", "stock", "brand"}


def test_zero_is_not_null(mapper):
    (p,) = mapper.map_records("api", [rec(qty=0)]).products
    assert p.fields["stock"].status is S.OK and p.fields["stock"].value == 0


def test_duplicates_are_kept_with_their_own_index(mapper):
    result = mapper.map_records("api", [rec(), rec(qty=9)])
    assert [(p.sku, p.index) for p in result.products] == [("A-1", 0), ("A-1", 1)]


def test_variants(mapper):
    options = [{"code": "a-1-s", "qty": 1}, {"code": "A-1-M", "qty": "2"}, "junk", {"qty": 5}]
    (p,) = mapper.map_records("api", [rec(options=options)]).products
    assert [v.sku for v in p.variants] == ["A-1-S", "A-1-M"]
    assert p.variants[1].fields["stock"].status is S.TYPE_MISMATCH
    assert len(p.variant_issues) == 2
    assert "variant 2 is string" in p.variant_issues[0]
    assert "variant 3" in p.variant_issues[1]


@pytest.mark.parametrize(
    ("options", "status"),
    [(None, S.NULL), ({"code": "x"}, S.TYPE_MISMATCH)],
)
def test_variant_container_problems(mapper, options, status):
    (p,) = mapper.map_records("api", [rec(options=options)]).products
    assert p.variants == () and p.variants_status is status


def test_missing_variant_container(mapper):
    record = rec()
    del record["options"]
    (p,) = mapper.map_records("api", [record]).products
    assert p.variants_status is S.MISSING


def test_to_dict_is_json_serialisable(mapper):
    result = mapper.map_records("api", [rec(qty="7"), {"qty": 1}])
    data = json.loads(json.dumps(result.to_dict()))
    product = data["products"][0]
    assert product["fields"]["price"] == {"value": "10.00", "status": "ok"}
    assert product["fields"]["stock"]["raw"] == "7"
    assert data["unmappable"][0]["index"] == 1


def test_mapper_does_not_mutate_input(mapper):
    record = rec(code=" a-1 ")
    snapshot = json.dumps(record, sort_keys=True)
    mapper.map_records("api", [record])
    assert json.dumps(record, sort_keys=True) == snapshot
