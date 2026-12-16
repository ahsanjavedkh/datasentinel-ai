"""How file locations are shown in the dashboard."""

from __future__ import annotations

from pathlib import Path


def display_path(path: Path | str, base: Path | None = None) -> str:
    """A path safe to show in the browser: relative to the project folder.

    Never the full location on disk (it reveals the user name and folder layout);
    a path outside the project folder is shown by its file name only.
    """
    path = Path(path).resolve()
    try:
        return path.relative_to((base or Path.cwd()).resolve()).as_posix() or "."
    except ValueError:
        return path.name
