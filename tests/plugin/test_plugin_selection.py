"""Tests for pytest plugin options."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest

from coverage_isolate import exceptions as plugin_exceptions
from coverage_isolate.plugin import (
    pytest_collection_finish,
)
from coverage_isolate.plugin_ import selection as plugin_selection
from coverage_isolate.plugin_ import state as plugin_state
from tests.plugin.conftest import PluginConfig

pytestmark = pytest.mark.usefixtures("ctrace_core")

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.helpers import WriteTestTree


def _call_source_resolver(
    config: PluginConfig,
    collected: tuple[Path, ...],
) -> dict[Path, tuple[Path, ...]]:
    """Call the source resolver with a minimal pytest configuration.

    Returns:
        Source-file to collected-test mappings.
    """
    resolver = cast(
        "Callable[[pytest.Config, tuple[Path, ...]], dict[Path, tuple[Path, ...]]]",
        vars(plugin_selection)["_resolve_source_tests"],
    )
    return resolver(cast("pytest.Config", config), collected)


@pytest.mark.parametrize(
    ("cli_threshold", "expected_threshold"),
    [(None, 85.0), (42.0, 42.0)],
)
def test_collection_finish_resolves_sources_and_threshold(
    write_plugin_project: WriteTestTree[Path],
    cli_threshold: float | None,
    expected_threshold: float,
) -> None:
    project = write_plugin_project(
        (
            "pyproject.toml",
            """\
[tool.coverage.run]
source = ["src"]
[tool.coverage.report]
fail_under = 85
[tool.coverage-isolate.test-roots]
"src" = "tests"
""",
        ),
        (
            "src/calc.py",
            """\
def calc() -> int:
    return 1
""",
        ),
        (
            "tests/test_calc.py",
            """\
def test_calc() -> None:
    assert True
""",
        ),
    )
    config = PluginConfig(
        project,
        cov_config=str(project / "pyproject.toml"),
        cov_fail_under=cli_threshold,
    )
    config.stash[plugin_state.THRESHOLD_KEY] = expected_threshold
    session = cast(
        "pytest.Session",
        SimpleNamespace(
            config=config,
            items=[SimpleNamespace(path=project / "tests/test_calc.py")],
        ),
    )

    pytest_collection_finish(session)

    source = project / "src/calc.py"
    assert config.stash[plugin_state.SOURCE_TESTS_KEY] == {
        source: (project / "tests/test_calc.py",),
    }
    assert config.stash[plugin_state.THRESHOLD_KEY] == expected_threshold
    assert config.option.cov_fail_under == 0


def test_resolve_source_tests_handles_module_and_directory_roots(
    write_plugin_project: WriteTestTree[Path],
) -> None:
    project = write_plugin_project(
        (
            "pyproject.toml",
            """\
[tool.coverage.run]
source = ["src", "widgets.calculate"]
[tool.coverage-isolate.test-paths]
"widgets/calculate.py" = "tests/test_widget.py"
""",
        ),
        ("src/calc.py", "VALUE = 1"),
        ("widgets/calculate.py", "VALUE = 2"),
        (
            "tests/test_calc.py",
            """\
def test_calc() -> None:
    assert True
""",
        ),
        (
            "tests/test_widget.py",
            """\
def test_widget() -> None:
    assert True
""",
        ),
    )
    config = PluginConfig(project)
    collected = (
        project / "tests/test_calc.py",
        project / "tests/test_widget.py",
    )

    mappings = _call_source_resolver(config, collected)

    assert mappings == {
        project / "src/calc.py": (project / "tests/test_calc.py",),
        project / "widgets/calculate.py": (project / "tests/test_widget.py",),
    }


def test_resolve_source_tests_resolves_module_file_directly(
    write_plugin_project: WriteTestTree[Path],
) -> None:
    project = write_plugin_project(
        (
            "pyproject.toml",
            """\
[tool.coverage.run]
source = ["widget"]
[tool.coverage-isolate.test-paths]
"widget.py" = "tests/test_widget.py"
""",
        ),
        ("widget.py", "VALUE = 2"),
        (
            "tests/test_widget.py",
            """\
def test_widget() -> None:
    assert True
""",
        ),
    )

    mappings = _call_source_resolver(
        PluginConfig(project),
        (project / "tests/test_widget.py",),
    )

    assert mappings == {
        project / "widget.py": (project / "tests/test_widget.py",),
    }


def test_resolve_source_tests_rejects_unresolvable_module_source(
    write_plugin_project: WriteTestTree[Path],
) -> None:
    project = write_plugin_project(
        (
            "pyproject.toml",
            """\
[tool.coverage.run]
source = ["missing_module"]
""",
        ),
    )

    with pytest.raises(
        plugin_exceptions.SourceDiscoveryError,
        match="resolvable Python module",
    ):
        _call_source_resolver(PluginConfig(project), ())


def test_resolve_source_tests_without_source_configuration(
    write_plugin_project: WriteTestTree[Path],
) -> None:
    project = write_plugin_project(
        ("pyproject.toml", "[tool.coverage-isolate]"),
    )

    with pytest.raises(
        plugin_exceptions.SourceDiscoveryError,
        match="requires coverage run:source",
    ):
        _call_source_resolver(PluginConfig(project), ())


def test_resolve_source_tests_rejects_empty_source_root(
    write_plugin_project: WriteTestTree[Path],
) -> None:
    project = write_plugin_project(
        (
            "pyproject.toml",
            """\
[tool.coverage.run]
source = ["src"]
""",
        ),
        directories=("src",),
    )

    with pytest.raises(pytest.UsageError, match="found no source files"):
        _call_source_resolver(PluginConfig(project), ())


def test_resolve_source_tests_uses_explicit_source_selection(
    write_plugin_project: WriteTestTree[Path],
) -> None:
    project = write_plugin_project(
        (
            "pyproject.toml",
            """\
[tool.coverage.run]
source = ["src"]
[tool.coverage-isolate.test-roots]
"src" = "tests"
""",
        ),
        ("src/calc.py", "VALUE = 1"),
        (
            "tests/test_calc.py",
            """\
def test_calc() -> None:
    assert True
""",
        ),
    )
    config = PluginConfig(project, iso_source=("src/calc.py",))

    mappings = _call_source_resolver(
        config,
        (project / "tests/test_calc.py",),
    )

    assert mappings == {
        project / "src/calc.py": (project / "tests/test_calc.py",),
    }


def test_collection_finish_returns_when_isolation_is_disabled(
    plugin_config: PluginConfig,
) -> None:
    plugin_config.iso = False
    session = cast(
        "pytest.Session",
        SimpleNamespace(config=plugin_config, items=[]),
    )

    pytest_collection_finish(session)

    assert plugin_state.SOURCE_TESTS_KEY not in plugin_config.stash


def test_collection_finish_skips_reporting_without_source_config(
    write_plugin_project: WriteTestTree[Path],
) -> None:
    project = write_plugin_project(
        ("pyproject.toml", "[tool.coverage-isolate]"),
    )
    config = PluginConfig(project)
    session = cast(
        "pytest.Session",
        SimpleNamespace(config=config, items=[]),
    )

    with pytest.raises(pytest.UsageError, match="requires coverage run:source"):
        pytest_collection_finish(session)


def test_collection_finish_reports_mapping_errors(
    plugin_config: PluginConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_mapping(*args: object) -> None:
        msg = "no mapping"
        raise plugin_exceptions.MappingError(msg)

    monkeypatch.setattr(plugin_selection, "_resolve_source_tests", fail_mapping)
    session = cast(
        "pytest.Session",
        SimpleNamespace(config=plugin_config, items=[]),
    )

    with pytest.raises(pytest.UsageError, match="no mapping"):
        pytest_collection_finish(session)


@pytest.mark.parametrize(
    ("section", "pattern"),
    [
        ("run", "*/generated.py"),
        ("run", "src/generated.py"),
        ("report", "*/generated.py"),
        ("report", "src/generated.py"),
    ],
)
def test_coverage_omit_patterns_exclude_sources_before_mapping(
    write_plugin_project: WriteTestTree[Path],
    section: str,
    pattern: str,
) -> None:
    project = write_plugin_project(
        (
            "pyproject.toml",
            f"""\
[tool.coverage.run]
source = ["src"]
[tool.coverage.{section}]
omit = ["{pattern}"]
[tool.coverage-isolate.test-paths]
"src/kept.py" = "tests/test_kept.py"
"""
            if section != "run"
            else f"""\
[tool.coverage.run]
source = ["src"]
omit = ["{pattern}"]
[tool.coverage-isolate.test-paths]
"src/kept.py" = "tests/test_kept.py"
""",
        ),
        ("src/kept.py", "VALUE = 1"),
        ("src/generated.py", "VALUE = 2"),
        ("tests/test_kept.py", "def test_kept(): pass"),
    )
    test_file = project / "tests/test_kept.py"

    mappings = _call_source_resolver(PluginConfig(project), (test_file,))

    assert mappings == {project / "src/kept.py": (test_file,)}
