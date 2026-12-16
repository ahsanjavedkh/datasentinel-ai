"""Named, deterministic string transforms used to normalise values before comparison.

In YAML a transform is either a bare name or a one-key mapping with arguments:

    transforms: [strip, upper]
    transforms: [{replace: {old: "/", new: " > "}}]

Transforms only normalise *representation* (case, whitespace, separators).
They must never hide real defects, so keep them minimal and explicit.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

StrFn = Callable[[str], str]
TransformSpec = str | dict[str, dict[str, str]]

_SIMPLE: dict[str, StrFn] = {
    "strip": str.strip,
    "lower": str.lower,
    "upper": str.upper,
    "collapse_whitespace": lambda s: " ".join(s.split()),
}


def _replace(old: str, new: str) -> StrFn:
    if not old:
        raise ValueError("replace: 'old' must not be empty")
    return lambda s: s.replace(old, new)


# name -> (required argument names, factory)
_PARAMETERISED: dict[str, tuple[tuple[str, ...], Callable[..., StrFn]]] = {
    "replace": (("old", "new"), _replace),
}

AVAILABLE_TRANSFORMS = tuple(sorted([*_SIMPLE, *_PARAMETERISED]))


def parse_transform(spec: Any) -> StrFn:
    """Turn one YAML transform spec into a function. Raises ValueError if invalid."""
    if isinstance(spec, str):
        if spec in _SIMPLE:
            return _SIMPLE[spec]
        if spec in _PARAMETERISED:
            raise ValueError(f"transform '{spec}' needs arguments")
        raise ValueError(f"unknown transform '{spec}'; available: {AVAILABLE_TRANSFORMS}")

    if isinstance(spec, dict) and len(spec) == 1:
        name, args = next(iter(spec.items()))
        if name not in _PARAMETERISED:
            raise ValueError(f"unknown transform '{name}'; available: {AVAILABLE_TRANSFORMS}")
        required, factory = _PARAMETERISED[name]
        if not isinstance(args, dict) or set(args) != set(required):
            raise ValueError(f"transform '{name}' requires exactly: {list(required)}")
        if not all(isinstance(v, str) for v in args.values()):
            raise ValueError(f"transform '{name}' arguments must be strings")
        return factory(**args)

    raise ValueError(f"invalid transform spec: {spec!r}")


def build_pipeline(specs: Iterable[Any]) -> StrFn:
    """Compose transforms left to right into one function."""
    fns = [parse_transform(s) for s in specs]

    def apply(value: str) -> str:
        for fn in fns:
            value = fn(value)
        return value

    return apply
