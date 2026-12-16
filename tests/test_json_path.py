import pytest

from datasentinel.core.json_path import get_path

DATA = {"links": {"next": "/p2"}, "options": [{"sku": "A"}, {"sku": "B"}], "zero": 0, "none": None}


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("links.next", "/p2"),
        ("options.1.sku", "B"),
        ("options.-1.sku", "B"),
        ("zero", 0),
        ("none", None),
    ],
)
def test_found(path, expected):
    assert get_path(DATA, path) == expected


@pytest.mark.parametrize("path", ["missing", "links.prev", "options.5.sku", "options.x", "zero.a"])
def test_missing_returns_default(path):
    assert get_path(DATA, path, default="D") == "D"


def test_missing_without_default_raises():
    with pytest.raises(KeyError):
        get_path(DATA, "links.prev")
