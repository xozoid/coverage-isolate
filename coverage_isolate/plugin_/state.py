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
DEFAULT_DATA_FILE_KEY = pytest.StashKey[bool]()
TEST_SELECTION_KEY = pytest.StashKey[bool]()
POSITIONAL_SOURCES_KEY = pytest.StashKey[frozenset[Path]]()
