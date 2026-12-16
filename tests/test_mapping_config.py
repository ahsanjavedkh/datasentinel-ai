import copy

import pytest
from pydantic import ValidationError

from datasentinel.config.models import FieldSpec, MappingConfig, RawType

BASE = {
    "source": {
        "match_key": {"path": "sku"},
        "fields": {"price": {"path": "price", "type": "decimal"}},
    },
    "destination": {
        "match_key": {"path": "code"},
        "fields": {"price": {"path": "p.amount", "type": "decimal", "raw_type": "string"}},
    },
}


def test_valid_mapping():
    cfg = MappingConfig.model_validate(BASE)
    assert cfg.destination.fields["price"].expected_raw_type is RawType.STRING
    assert cfg.source.fields["price"].expected_raw_type is RawType.NUMBER


def test_default_type_is_string():
    assert FieldSpec(path="x").expected_raw_type is RawType.STRING


def test_fields_must_match_on_both_sides():
    data = copy.deepcopy(BASE)
    data["source"]["fields"]["stock"] = {"path": "stock", "type": "integer"}
    with pytest.raises(ValidationError, match="only in source: \\['stock'\\]"):
        MappingConfig.model_validate(data)


def test_variants_must_be_on_both_sides():
    data = copy.deepcopy(BASE)
    data["source"]["variants"] = {"path": "variants", "match_key": {"path": "sku"}}
    with pytest.raises(ValidationError, match="both sides"):
        MappingConfig.model_validate(data)


def test_variant_fields_must_match():
    data = copy.deepcopy(BASE)
    data["source"]["variants"] = {"path": "v", "match_key": {"path": "sku"},
                                  "fields": {"stock": {"path": "stock", "type": "integer"}}}
    data["destination"]["variants"] = {"path": "o", "match_key": {"path": "code"}}
    with pytest.raises(ValidationError, match="same variant fields"):
        MappingConfig.model_validate(data)


@pytest.mark.parametrize(
    "spec",
    [
        {"path": "price", "type": "decimal", "transforms": ["strip"]},  # transform on non-string
        {"path": "x", "transforms": ["shout"]},                          # unknown transform
        {"path": "x", "type": "float"},                                  # unknown type
        {"path": "x", "raw_type": "text"},                               # unknown raw type
        {"path": ""},                                                    # empty path
        {"path": "x", "extra": 1},                                       # unknown key
    ],
)
def test_invalid_field_specs(spec):
    with pytest.raises(ValidationError):
        FieldSpec.model_validate(spec)


def test_field_names_must_be_snake_case():
    data = copy.deepcopy(BASE)
    for side in ("source", "destination"):
        data[side]["fields"]["Price Amount"] = data[side]["fields"].pop("price")
    with pytest.raises(ValidationError, match="snake_case"):
        MappingConfig.model_validate(data)


def test_bad_key_transform_rejected():
    data = copy.deepcopy(BASE)
    data["source"]["match_key"]["transforms"] = ["nope"]
    with pytest.raises(ValidationError, match="unknown transform"):
        MappingConfig.model_validate(data)
