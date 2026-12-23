from __future__ import annotations

import shutil
import sys
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest

from coverage_isolate.plugin_ import contexts as coverage_contexts

if TYPE_CHECKING:
    from pathlib import Path

    from tests.helpers import TreePaths, WriteTestTree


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


@dataclass
class PluginConfig:
    """Minimal pytest configuration for plugin hook tests."""

    rootpath: Path
    iso: bool = True
    iso_source: tuple[str, ...] = ()
    cov_context: str | None = None
    cov_append: bool = False
    cov_config: str | bool = True
    cov_fail_under: float | None = None
    option: SimpleNamespace = field(
        default_factory=lambda: SimpleNamespace(cov_fail_under=None),
    )
    stash: pytest.Stash = field(default_factory=pytest.Stash)
    pluginmanager: object = None

    def getoption(self, name: str, default: object = None) -> object:
        """Return an option or the supplied default."""
        return getattr(self, name, default)


@pytest.fixture
def plugin_config(write_test_tree: WriteTestTree[TreePaths]) -> PluginConfig:
    """Provide a valid project and configuration for isolation.

    Returns:
        The test plugin configuration.
    """
    root = write_test_tree(("pyproject.toml", "[tool.coverage-isolate]")).root
    return PluginConfig(root)


@pytest.fixture
def write_plugin_project(
    write_test_tree: WriteTestTree[TreePaths],
    plugin_config: PluginConfig,
) -> WriteTestTree[Path]:
    """Create a plugin project and return its root.

    Returns:
        A factory that returns the project root.
    """

    def write(
        *files: str | tuple[str, str],
        directories: tuple[str, ...] = (),
    ) -> Path:
        return write_test_tree(*files, directories=directories).root

    return write


@pytest.fixture
def sample_plugin_project(
    write_plugin_project: WriteTestTree[Path],
) -> Path:
    """Create a minimal runnable plugin project.

    Returns:
        The project root.
    """
    return write_plugin_project(
        (
            "pyproject.toml",
            """\
[tool.coverage.run]
source = ["measured"]
[tool.coverage-isolate.test-paths]
"measured.py" = "test_sample.py"
""",
        ),
        (
            "measured.py",
            """\
def value() -> int:
    return 1
""",
        ),
        (
            "test_sample.py",
            """\
import measured


def test_sample():
    assert measured.value() == 1
""",
        ),
    )


@pytest.fixture
def item(plugin_config: PluginConfig) -> pytest.Item:
    """Provide a test item rooted in the temporary project.

    Returns:
        A minimal pytest item.
    """

    class Item:
        config = plugin_config
        path = plugin_config.rootpath / "tests" / "test_sample.py"

    return cast("pytest.Item", Item())


@pytest.fixture
def contexts(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Capture coverage context changes.

    Returns:
        The recorded context names.
    """
    recorded: list[str] = []

    class Coverage:
        @staticmethod
        def switch_context(context: str) -> None:
            recorded.append(context)

    def current_coverage() -> Coverage:
        return Coverage()

    monkeypatch.setattr(
        coverage_contexts.coverage.Coverage,
        "current",
        current_coverage,
    )
    return recorded
