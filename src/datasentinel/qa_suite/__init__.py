"""Data QA suite (Phase 7): a DataSentinel run expressed as pytest test cases.

Run it with `datasentinel qa` (recommended: writes JUnit XML + JSON reports), or
directly: `pytest <this folder> --ds-config path/to/config.yaml`.

Unlike the project's unit tests in tests/, these tests check *your data*:
they call the APIs in the configuration and fail when the data breaks the
business rules, so CI pipelines can block a bad sync or release.
"""

from pathlib import Path

SUITE_DIR = Path(__file__).resolve().parent
