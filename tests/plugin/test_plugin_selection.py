"""Tests for pytest plugin options."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest

from coverage_isolate import exceptions as plugin_exceptions
from coverage_isolate.config import load_config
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

    from coverage_isolate.config.types import CoverageIsolateConfig
    from tests.helpers import WriteTestTree

    type MapSelectedSources = Callable[
        [tuple[Path, ...], CoverageIsolateConfig, pytest.Config],
        dict[Path, tuple[Path, ...]],
    ]


_report_selections = cast(
    "Callable[[pytest.Config], list[str]]",
    vars(plugin_selection)["_report_selections"],
)
_normalize_module_sources = cast(
    "Callable[[CoverageIsolateConfig], CoverageIsolateConfig]",
    vars(plugin_selection)["_normalize_module_sources"],
)
_map_selected_sources = cast(
    "MapSelectedSources",
    vars(plugin_selection)["_map_selected_sources"],
)


@pytest.fixture
def source_argument_project(write_plugin_project: WriteTestTree[Path]) -> Path:
    """Create a project with a conventional source-to-test mapping.

    Returns:
        The project root.
    """
    return write_plugin_project(
        ("pyproject.toml", "[tool.coverage.run]\nsource = ['src']\n"),
        ("src/example.py", "VALUE = 1\n"),
        ("src/test_example.py", ""),
        ("src/example_test.py", ""),
        ("tests/test_example.py", "def test_example(): pass\n"),
    )


def _early_config(root: Path, arguments: list[str]) -> pytest.Config:
    return cast(
        "pytest.Config",
        SimpleNamespace(
            rootpath=root,
            invocation_params=SimpleNamespace(dir=root),
            known_args_namespace=SimpleNamespace(file_or_dir=arguments),
            stash=pytest.Stash(),
        ),
    )


def test_source_argument_is_translated(source_argument_project: Path) -> None:
    project = source_argument_project
    config = _early_config(project, ["src/example.py"])
    args = ["--iso", "src/example.py"]

    plugin_selection.select_source_arguments(config, args)

    assert args == [
        f"--iso-source={project / 'src/example.py'}",
        "--iso",
        str(project / "tests/test_example.py"),
    ]


def test_mixed_arguments_record_both_selection_types(
    source_argument_project: Path,
) -> None:
    project = source_argument_project
    config = _early_config(project, ["src/example.py", "tests/test_example.py"])
    args = ["src/example.py", "tests/test_example.py"]

    plugin_selection.select_source_arguments(config, args)

    assert config.stash[plugin_state.TEST_SELECTION_KEY]
    assert config.stash[plugin_state.POSITIONAL_SOURCES_KEY] == {
        project / "src/example.py",
    }
    assert _report_selections(config) == []


def test_module_source_argument_maps_to_tests(
    write_plugin_project: WriteTestTree[Path],
) -> None:
    root = write_plugin_project(
        ("pyproject.toml", "[tool.coverage.run]\nsource = ['pkg.module']\n"),
        ("pkg/module.py", "VALUE = 1\n"),
        ("tests/test_module.py", "def test_module(): pass\n"),
    )
    config = _early_config(root, ["pkg/module.py"])
    args = ["pkg/module.py"]

    plugin_selection.select_source_arguments(config, args)

    assert args == [
        f"--iso-source={root / 'pkg/module.py'}",
        str(root / "tests/test_module.py"),
    ]


def test_unresolvable_module_source_keeps_original_path(
    write_plugin_project: WriteTestTree[Path],
) -> None:
    root = write_plugin_project(
        ("pyproject.toml", "[tool.coverage.run]\nsource = ['pkg.missing']\n"),
    )
    project = load_config(root)

    result = _normalize_module_sources(project)

    assert result.source == ("pkg.missing",)


def test_project_without_sources_keeps_configuration(
    plugin_config: PluginConfig,
) -> None:
    project = load_config(plugin_config.rootpath)

    result = _normalize_module_sources(project)

    assert result == project


@pytest.mark.parametrize("explicit", [False, True])
def test_selected_mapping_error_is_not_suppressed(
    source_argument_project: Path,
    explicit: bool,
) -> None:
    root = source_argument_project
    source = root / "src/example.py"
    project = load_config(root)
    if explicit:
        project = replace(project, test_paths={source: (root / "missing.py",)})
    else:
        (root / "tests/test_example.py").unlink()
    config = _early_config(root, [])
    config.stash[plugin_state.TEST_SELECTION_KEY] = True
    config.stash[plugin_state.POSITIONAL_SOURCES_KEY] = frozenset({source})

    with pytest.raises(plugin_exceptions.MappingError):
        _map_selected_sources((source,), project, config)


def test_unrelated_conventional_mapping_error_is_ignored(
    source_argument_project: Path,
) -> None:
    root = source_argument_project
    source = root / "src/unmapped.py"
    source.write_text("", encoding="utf-8")
    config = _early_config(root, [])
    config.stash[plugin_state.TEST_SELECTION_KEY] = True

    result = _map_selected_sources(
        (source,),
        load_config(root),
        config,
    )

    assert result == {}


def test_overlapping_test_targets_are_deduplicated(
    write_plugin_project: WriteTestTree[Path],
) -> None:
    project = write_plugin_project(
        (
            "pyproject.toml",
            """\
[tool.coverage.run]
source = ["src"]
[tool.coverage-isolate.test-paths]
"src/a.py" = "tests"
"src/b.py" = "tests/test_b.py"
""",
        ),
        ("src/a.py", ""),
        ("src/b.py", ""),
        ("tests/test_b.py", "def test_b(): pass\n"),
    )
    config = _early_config(project, ["src/a.py", "src/b.py"])
    args = ["src/a.py", "src/b.py"]

    plugin_selection.select_source_arguments(config, args)

    assert args == [
        f"--iso-source={project / 'src/a.py'}",
        f"--iso-source={project / 'src/b.py'}",
        str(project / "tests"),
    ]


@pytest.mark.parametrize(
    "argument",
    [
        "tests/test_example.py",
        "src/test_example.py",
        "src/example_test.py",
        "missing",
        "src/example.py::test_x",
    ],
)
def test_non_source_argument_remains_unchanged(
    source_argument_project: Path,
    argument: str,
) -> None:
    config = _early_config(source_argument_project, [argument])
    args = [argument]

    plugin_selection.select_source_arguments(config, args)

    assert args == [argument]
    assert config.stash[plugin_state.TEST_SELECTION_KEY]


def test_source_argument_missing_mapping_raises(
    source_argument_project: Path,
) -> None:
    source = source_argument_project / "src/unmapped.py"
    source.write_text("VALUE = 1\n", encoding="utf-8")
    config = _early_config(source_argument_project, ["src/unmapped.py"])

    with pytest.raises(pytest.UsageError, match="No test target found"):
        plugin_selection.select_source_arguments(config, ["src/unmapped.py"])


def test_empty_source_directory_raises(source_argument_project: Path) -> None:
    directory = source_argument_project / "src/empty"
    directory.mkdir()
    config = _early_config(source_argument_project, ["src/empty"])

    with pytest.raises(pytest.UsageError, match="No source files found"):
        plugin_selection.select_source_arguments(config, ["src/empty"])


def test_test_directory_inside_source_root_is_not_translated(
    write_plugin_project: WriteTestTree[Path],
) -> None:
    project = write_plugin_project(
        (
            "pyproject.toml",
            (
                "[tool.coverage.run]\nsource = ['src']\n"
                "[tool.coverage-isolate.test-roots]\n'src' = 'src/tests'\n"
            ),
        ),
        ("src/tests/test_example.py", "def test_example(): pass\n"),
    )
    config = _early_config(project, ["src/tests"])
    args = ["src/tests"]

    plugin_selection.select_source_arguments(config, args)

    assert args == ["src/tests"]
    assert config.stash[plugin_state.TEST_SELECTION_KEY]


def test_test_selection_filters_unrelated_source_mappings(
    plugin_config: PluginConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = plugin_config.rootpath
    selected = root / "tests/test_selected.py"
    other = root / "tests/test_other.py"
    mappings = {
        root / "selected.py": (selected, other),
        root / "other.py": (other,),
    }

    def resolve(
        config: pytest.Config,
        collected: tuple[Path, ...],
    ) -> dict[Path, tuple[Path, ...]]:
        return mappings

    monkeypatch.setattr(plugin_selection, "_resolve_source_tests", resolve)
    plugin_config.stash[plugin_state.TEST_SELECTION_KEY] = True
    session = cast(
        "pytest.Session",
        SimpleNamespace(config=plugin_config, items=[SimpleNamespace(path=selected)]),
    )

    plugin_selection.finish_collection(session)

    assert plugin_config.stash[plugin_state.SOURCE_TESTS_KEY] == {
        root / "selected.py": (selected,),
    }


def test_test_selection_without_source_mapping_fails(
    plugin_config: PluginConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    selected = plugin_config.rootpath / "tests/test_selected.py"

    def resolve(
        config: pytest.Config,
        collected: tuple[Path, ...],
    ) -> dict[Path, tuple[Path, ...]]:
        return {}

    monkeypatch.setattr(plugin_selection, "_resolve_source_tests", resolve)
    plugin_config.stash[plugin_state.TEST_SELECTION_KEY] = True
    session = cast(
        "pytest.Session",
        SimpleNamespace(config=plugin_config, items=[SimpleNamespace(path=selected)]),
    )

    with pytest.raises(pytest.UsageError, match="no source mappings"):
        plugin_selection.finish_collection(session)


def test_mixed_selection_preserves_all_mapped_tests_for_source(
    plugin_config: PluginConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = plugin_config.rootpath
    selected = root / "tests/test_selected.py"
    other = root / "tests/test_other.py"
    source = root / "source.py"

    def resolve(
        config: pytest.Config,
        collected: tuple[Path, ...],
    ) -> dict[Path, tuple[Path, ...]]:
        return {source: (selected, other)}

    monkeypatch.setattr(plugin_selection, "_resolve_source_tests", resolve)
    plugin_config.stash[plugin_state.TEST_SELECTION_KEY] = True
    plugin_config.stash[plugin_state.POSITIONAL_SOURCES_KEY] = frozenset({source})
    session = cast(
        "pytest.Session",
        SimpleNamespace(config=plugin_config, items=[SimpleNamespace(path=selected)]),
    )

    plugin_selection.finish_collection(session)

    assert plugin_config.stash[plugin_state.SOURCE_TESTS_KEY] == {
        source: (selected, other),
    }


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
