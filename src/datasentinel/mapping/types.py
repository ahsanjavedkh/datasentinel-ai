"""Strict, deterministic type checking and conversion for mapped fields.

The goal is to *observe* data quality, not to repair it:
  - the raw JSON type is checked against the type the API is expected to send;
  - a best-effort converted value is still produced when possible, so later
    phases can report e.g. "stock is the string '100' (= 100)".
Prices become Decimal (never float) so 89.5 and "89.50" compare exactly.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any

from datasentinel.config.models import CanonicalType, RawType

_INT_PATTERN = re.compile(r"^[+-]?\d+$")


class FieldStatus(StrEnum):
    OK = "ok"
    MISSING = "missing"              # key absent from the record
    NULL = "null"                    # key present, value null
    TYPE_MISMATCH = "type_mismatch"  # wrong JSON type (value may still be converted)
    INVALID = "invalid"              # right JSON type, unusable content (e.g. "abc" as price)


@dataclass(frozen=True)
class Conversion:
    value: Any
    status: FieldStatus
    message: str | None = None


def json_type_name(raw: Any) -> str:
    if raw is None:
        return "null"
    if isinstance(raw, bool):
        return "boolean"
    if isinstance(raw, int):
        return "integer"
    if isinstance(raw, float):
        return "number"
    if isinstance(raw, str):
        return "string"
    if isinstance(raw, dict):
        return "object"
    if isinstance(raw, list):
        return "array"
    return type(raw).__name__


def matches_raw_type(raw: Any, expected: RawType) -> bool:
    is_bool = isinstance(raw, bool)
    return {
        RawType.ANY: True,
        RawType.STRING: isinstance(raw, str),
        RawType.INTEGER: isinstance(raw, int) and not is_bool,
        RawType.NUMBER: isinstance(raw, int | float) and not is_bool,
        RawType.BOOLEAN: is_bool,
        RawType.OBJECT: isinstance(raw, dict),
    }[expected]


class _Unconvertible(Exception):
    pass


def _to_string(raw: Any) -> str:
    if isinstance(raw, str):
        return raw
    if isinstance(raw, int | float) and not isinstance(raw, bool):
        return str(raw)
    raise _Unconvertible


def _to_integer(raw: Any) -> int:
    if isinstance(raw, bool):
        raise _Unconvertible
    if isinstance(raw, int):
        return raw
    if isinstance(raw, float) and raw.is_integer():
        return int(raw)
    if isinstance(raw, str) and _INT_PATTERN.match(raw.strip()):
        return int(raw.strip())
    raise _Unconvertible


def _to_decimal(raw: Any) -> Decimal:
    if isinstance(raw, bool):
        raise _Unconvertible
    if isinstance(raw, int | float | str):
        try:
            value = Decimal(str(raw).strip())  # str() keeps 0.1 as 0.1, not binary noise
        except InvalidOperation as exc:
            raise _Unconvertible from exc
        if not value.is_finite():
            raise _Unconvertible
        return value
    raise _Unconvertible


def _to_boolean(raw: Any) -> bool:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str) and raw.strip().lower() in {"true", "false"}:
        return raw.strip().lower() == "true"
    raise _Unconvertible


def _to_object(raw: Any) -> dict:
    if isinstance(raw, dict):
        return raw
    raise _Unconvertible


_CONVERTERS = {
    CanonicalType.STRING: _to_string,
    CanonicalType.INTEGER: _to_integer,
    CanonicalType.DECIMAL: _to_decimal,
    CanonicalType.BOOLEAN: _to_boolean,
    CanonicalType.OBJECT: _to_object,
}


def convert(raw: Any, target: CanonicalType, expected_raw: RawType) -> Conversion:
    """Check `raw` against `expected_raw` and convert it to `target`. Never raises."""
    if raw is None:
        return Conversion(None, FieldStatus.NULL, "value is null")

    try:
        value = _CONVERTERS[target](raw)
    except _Unconvertible:
        value = None

    got = json_type_name(raw)
    if not matches_raw_type(raw, expected_raw):
        suffix = f" (converted to {value!r})" if value is not None else ""
        return Conversion(
            value, FieldStatus.TYPE_MISMATCH,
            f"expected {expected_raw.value}, got {got} {raw!r}{suffix}",
        )
    if value is None:
        return Conversion(None, FieldStatus.INVALID, f"cannot read {raw!r} as {target.value}")
    return Conversion(value, FieldStatus.OK)
