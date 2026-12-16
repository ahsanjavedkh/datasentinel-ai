from decimal import Decimal

import pytest

from datasentinel.config.models import CanonicalType as C
from datasentinel.config.models import RawType as R
from datasentinel.mapping.transforms import build_pipeline, parse_transform
from datasentinel.mapping.types import FieldStatus as S
from datasentinel.mapping.types import convert

# -- transforms --------------------------------------------------------------


@pytest.mark.parametrize(
    ("specs", "value", "expected"),
    [
        (["strip"], "  SKU-1 ", "SKU-1"),
        (["strip", "upper"], " sku-1 ", "SKU-1"),
        (["lower"], "ABC", "abc"),
        (["collapse_whitespace"], " a   b \t c ", "a b c"),
        ([{"replace": {"old": "/", "new": " > "}}], "Home/Kitchen", "Home > Kitchen"),
        ([], "unchanged ", "unchanged "),
    ],
)
def test_pipeline(specs, value, expected):
    assert build_pipeline(specs)(value) == expected


@pytest.mark.parametrize(
    "spec",
    [
        "nope",
        "replace",                                   # needs args
        {"replace": {"old": "/"}},                   # missing 'new'
        {"replace": {"old": "", "new": "x"}},        # empty 'old'
        {"replace": {"old": "/", "new": 1}},         # non-string arg
        {"strip": {}, "upper": {}},                  # two keys
        {"unknown": {"a": "b"}},
        42,
    ],
)
def test_invalid_transform_specs(spec):
    with pytest.raises(ValueError):
        parse_transform(spec)


# -- type conversion ---------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "target", "expected_raw", "value", "status"),
    [
        # happy paths
        ("Sonora", C.STRING, R.STRING, "Sonora", S.OK),
        (25, C.INTEGER, R.INTEGER, 25, S.OK),
        (0, C.INTEGER, R.INTEGER, 0, S.OK),
        (89.5, C.DECIMAL, R.NUMBER, Decimal("89.5"), S.OK),
        (0.1, C.DECIMAL, R.NUMBER, Decimal("0.1"), S.OK),          # no float noise
        ("199.99", C.DECIMAL, R.STRING, Decimal("199.99"), S.OK),  # API sends strings
        (True, C.BOOLEAN, R.BOOLEAN, True, S.OK),
        ({"color": "Black"}, C.OBJECT, R.OBJECT, {"color": "Black"}, S.OK),
        (5, C.DECIMAL, R.NUMBER, Decimal("5"), S.OK),               # int is a number
        # nulls
        (None, C.DECIMAL, R.NUMBER, None, S.NULL),
        # type mismatches keep a converted value when possible
        ("100", C.INTEGER, R.INTEGER, 100, S.TYPE_MISMATCH),
        (5.0, C.INTEGER, R.INTEGER, 5, S.TYPE_MISMATCH),
        ("89.50", C.DECIMAL, R.NUMBER, Decimal("89.50"), S.TYPE_MISMATCH),
        (199.99, C.DECIMAL, R.STRING, Decimal("199.99"), S.TYPE_MISMATCH),
        (1001, C.STRING, R.STRING, "1001", S.TYPE_MISMATCH),
        ("true", C.BOOLEAN, R.BOOLEAN, True, S.TYPE_MISMATCH),
        (True, C.INTEGER, R.INTEGER, None, S.TYPE_MISMATCH),        # bool is not an int
        ([1, 2], C.STRING, R.STRING, None, S.TYPE_MISMATCH),
        ("one hundred", C.INTEGER, R.INTEGER, None, S.TYPE_MISMATCH),
        # right JSON type, unusable content
        ("abc", C.DECIMAL, R.STRING, None, S.INVALID),
        ("NaN", C.DECIMAL, R.STRING, None, S.INVALID),
        ("Infinity", C.DECIMAL, R.STRING, None, S.INVALID),
        (5.5, C.INTEGER, R.NUMBER, None, S.INVALID),
        # any
        ("7", C.INTEGER, R.ANY, 7, S.OK),
    ],
)
def test_convert(raw, target, expected_raw, value, status):
    result = convert(raw, target, expected_raw)
    assert result.status is status
    assert result.value == value
    if status is not S.OK:
        assert result.message


def test_decimal_string_and_number_compare_equal():
    a = convert(89.5, C.DECIMAL, R.NUMBER).value
    b = convert("89.50", C.DECIMAL, R.STRING).value
    assert a == b
