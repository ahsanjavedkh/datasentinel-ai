"""Tiny dotted-path lookup for nested JSON, e.g. "links.next" or "options.0.sku".

Used by the connector (items_path, next_link_path) and later by the mapping engine.
"""

from __future__ import annotations

from typing import Any

MISSING: Any = object()


def get_path(data: Any, path: str, default: Any = MISSING) -> Any:
    """Follow `path` through dicts (by key) and lists (by integer index).

    Returns `default` when any segment is absent; raises KeyError if no default is given.
    """
    current = data
    for segment in path.split("."):
        if isinstance(current, dict) and segment in current:
            current = current[segment]
        elif isinstance(current, list) and segment.lstrip("-").isdigit():
            index = int(segment)
            if not -len(current) <= index < len(current):
                return _missing(path, default)
            current = current[index]
        else:
            return _missing(path, default)
    return current


def _missing(path: str, default: Any) -> Any:
    if default is MISSING:
        raise KeyError(path)
    return default
