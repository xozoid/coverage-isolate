"""Shared pytest stash keys for isolation."""

from __future__ import annotations

from pathlib import Path

import coverage
import pytest

COLLECTION_CONTEXT = "coverage-isolate:collection"
COLLECTION_SOURCES_KEY = pytest.StashKey[frozenset[Path]]()

COVERAGE_KEY = pytest.StashKey[coverage.Coverage]()
EXECUTED_CONTEXTS_KEY = pytest.StashKey[set[str]]()
CONTEXTS_KEY = pytest.StashKey[set[str]]()
SOURCE_TESTS_KEY = pytest.StashKey[dict[Path, tuple[Path, ...]]]()
THRESHOLD_KEY = pytest.StashKey[float | None]()
