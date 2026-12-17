"""Shared pytest stash keys for isolation."""

from __future__ import annotations

from pathlib import Path

import coverage
import pytest

COVERAGE_KEY = pytest.StashKey[coverage.Coverage]()
CONTEXTS_KEY = pytest.StashKey[set[str]]()
SOURCE_TESTS_KEY = pytest.StashKey[dict[Path, tuple[Path, ...]]]()
THRESHOLD_KEY = pytest.StashKey[float | None]()
