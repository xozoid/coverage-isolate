from __future__ import annotations

import shutil
import sys
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pathlib import Path


_SYSMON_MARKS = pytest.mark.skipif(
    not hasattr(sys, "monitoring"),
    reason="sys.monitoring is unavailable",
)


@pytest.fixture
def ctrace_core(monkeypatch: pytest.MonkeyPatch) -> None:
    """Use CTracer for tests that require a fixed coverage core."""
    monkeypatch.setenv("COVERAGE_CORE", "ctrace")


@pytest.fixture(params=["ctrace", pytest.param("sysmon", marks=_SYSMON_MARKS)])
def coverage_core(
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
) -> str:
    """Select a coverage core for the subprocess.

    Returns:
        The selected core name.
    """
    core: str = request.param
    monkeypatch.setenv("COVERAGE_CORE", core)
    return core


@pytest.fixture
def copied_project(project: str, data_dir: Path, tmp_path: Path) -> Path:
    """Copy a plugin fixture project into a temporary directory.

    Only the project's seven source and configuration files are copied, so
    generated coverage and pytest cache files never affect the test run.

    Returns:
        The temporary project directory.
    """
    source = data_dir / "projects" / project
    for relative_path in (
        "pyproject.toml",
        "mock/__init__.py",
        "mock/add.py",
        "mock/subtract.py",
        "tests/__init__.py",
        "tests/test_add.py",
        "tests/test_subtract.py",
    ):
        destination = tmp_path / relative_path
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / relative_path, destination)
    return tmp_path
