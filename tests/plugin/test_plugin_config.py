"""Tests for pytest plugin options."""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest

from coverage_isolate import plugin
from coverage_isolate.plugin import (
    pytest_configure,
    pytest_load_initial_conftests,
)
from coverage_isolate.plugin_ import config as plugin_options
from coverage_isolate.plugin_ import contexts as coverage_contexts
from coverage_isolate.plugin_ import state as plugin_state
from tests.plugin.conftest import PluginConfig

pytestmark = pytest.mark.usefixtures("ctrace_core")

if TYPE_CHECKING:
    from tests.helpers import WriteTestTree


_DYNAMIC_CONTEXT_CONFIG = """\
[run]
dynamic_context = test_function
"""
_UNKNOWN_CONFIG = """\
[tool.coverage-isolate]
unknown = true
"""


def test_default_coverage_file_environment_is_restored(
    sample_plugin_project: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("COVERAGE_FILE", raising=False)
    config = SimpleNamespace(
        rootpath=sample_plugin_project,
        known_args_namespace=SimpleNamespace(
            iso=True,
            cov_source=None,
            cov_fail_under=None,
            cov_config=str(sample_plugin_project / "pyproject.toml"),
        ),
        stash=pytest.Stash(),
    )
    hook = pytest_load_initial_conftests(cast("pytest.Config", config), [])
    next(hook)
    assert os.environ["COVERAGE_FILE"] == str(
        sample_plugin_project / ".coverage-isolate",
    )

    plugin.pytest_unconfigure(cast("pytest.Config", config))

    assert "COVERAGE_FILE" not in os.environ


def test_unconfigure_preserves_explicit_coverage_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("COVERAGE_FILE", "custom")
    config = cast("pytest.Config", SimpleNamespace(stash=pytest.Stash()))

    plugin.pytest_unconfigure(config)

    assert os.environ["COVERAGE_FILE"] == "custom"


def _run_early_hook(config: pytest.Config) -> None:
    """Run pytest's early configuration hook once."""
    hook = pytest_load_initial_conftests(config, [])
    next(hook)


def test_pytest_configure_allows_isolation_to_be_disabled(
    plugin_config: PluginConfig,
) -> None:
    plugin_config.iso = False

    pytest_configure(plugin_config)


def test_iso_source_requires_iso(plugin_config: PluginConfig) -> None:
    plugin_config.iso = False
    plugin_config.iso_source = ("src/one.py",)

    with pytest.raises(pytest.UsageError, match=r"--iso-source requires --iso"):
        pytest_configure(plugin_config)


@pytest.mark.parametrize(
    ("cov_source", "expected_args", "expected_source"),
    [
        pytest.param(None, ["--cov"], [True], id="enables-coverage"),
        pytest.param(["src"], [], ["src"], id="preserves-coverage-options"),
    ],
)
def test_load_initial_conftests_configures_coverage_for_iso(
    cov_source: list[str] | None,
    expected_args: list[str],
    expected_source: list[str | bool],
) -> None:
    early_config = SimpleNamespace(
        known_args_namespace=SimpleNamespace(
            iso=True,
            cov_source=cov_source,
            cov_fail_under=None,
        ),
        rootpath=Path.cwd(),
        stash=pytest.Stash(),
    )
    args: list[str] = []
    hook = pytest_load_initial_conftests(cast("pytest.Config", early_config), args)

    next(hook)

    assert args == [*expected_args, "--cov-fail-under=0", "--cov-report="]
    assert early_config.known_args_namespace.cov_source == expected_source


def test_load_initial_conftests_preserves_unset_threshold(
    write_plugin_project: WriteTestTree[Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = write_plugin_project(
        (
            "pyproject.toml",
            """\
[tool.coverage-isolate]
[tool.coverage.run]
""",
        ),
    )
    early_config = SimpleNamespace(
        known_args_namespace=SimpleNamespace(
            iso=True,
            cov_source=["src"],
            cov_fail_under=None,
            cov_config=str(project / "pyproject.toml"),
        ),
        rootpath=project,
        stash=pytest.Stash(),
    )

    class ConfiguredCoverage:
        @staticmethod
        def get_option(name: str) -> None:
            assert name == "report:fail_under"

    def configured_coverage(*, config_file: str | bool) -> ConfiguredCoverage:
        del config_file
        return ConfiguredCoverage()

    monkeypatch.setattr(
        coverage_contexts.coverage,
        "Coverage",
        configured_coverage,
    )

    def validate(_config: pytest.Config) -> None:
        return None

    monkeypatch.setattr(plugin_options, "_validate_early_options", validate)
    hook = pytest_load_initial_conftests(cast("pytest.Config", early_config), [])

    next(hook)

    assert early_config.stash[plugin_state.THRESHOLD_KEY] is None


def test_load_initial_conftests_inserts_coverage_before_separator() -> None:
    early_config = SimpleNamespace(
        known_args_namespace=SimpleNamespace(
            iso=True,
            cov_source=None,
            cov_fail_under=None,
        ),
        rootpath=Path.cwd(),
        stash=pytest.Stash(),
    )
    args = ["--iso", "--", "test_sample.py"]

    hook = pytest_load_initial_conftests(cast("pytest.Config", early_config), args)
    next(hook)

    assert args == [
        "--iso",
        "--cov",
        "--cov-fail-under=0",
        "--cov-report=",
        "--",
        "test_sample.py",
    ]


def test_load_initial_conftests_skips_isolation_setup_when_disabled() -> None:
    early_config = SimpleNamespace(
        known_args_namespace=SimpleNamespace(iso=False, cov_source=None),
    )
    args = ["test_sample.py"]
    hook = pytest_load_initial_conftests(cast("pytest.Config", early_config), args)

    next(hook)
    with pytest.raises(StopIteration):
        next(hook)

    assert args == ["test_sample.py"]


@pytest.mark.parametrize(
    ("selected_core", "expected_environment", "raises"),
    [
        (None, "ctrace", False),
        ("ctrace", None, False),
        ("sysmon", None, True),
    ],
)
def test_load_initial_conftests_selects_safe_core(
    monkeypatch: pytest.MonkeyPatch,
    selected_core: str | None,
    expected_environment: str | None,
    raises: bool,
) -> None:
    early_config = SimpleNamespace(
        known_args_namespace=SimpleNamespace(
            iso=True,
            cov_source=["src"],
            cov_fail_under=73,
        ),
        stash=pytest.Stash(),
    )
    monkeypatch.delenv("COVERAGE_CORE", raising=False)

    def validate_early_options(_config: pytest.Config) -> str | None:
        return selected_core

    monkeypatch.setattr(
        plugin_options,
        "_validate_early_options",
        validate_early_options,
    )
    args = ["--cov-fail-under", "73", "--cov-fail-under=80"]
    hook = pytest_load_initial_conftests(cast("pytest.Config", early_config), args)

    if raises:
        with pytest.raises(
            pytest.UsageError,
            match=r"cannot use coverage\.py's sysmon",
        ):
            next(hook)
    else:
        next(hook)

    assert os.environ.get("COVERAGE_CORE") == expected_environment
    assert early_config.stash[plugin_state.THRESHOLD_KEY] == 73
    assert args == ["--cov-fail-under=0", "--cov-report="]
    assert early_config.known_args_namespace.cov_fail_under == pytest.approx(0.0)


@pytest.mark.parametrize(
    ("option", "value", "message"),
    [
        ("cov_context", "test", "pytest-cov's --cov-context"),
        ("cov_append", True, "cannot be combined with --cov-append"),
    ],
)
def test_early_validation_rejects_incompatible_pytest_cov_options(
    plugin_config: PluginConfig,
    option: str,
    value: object,
    message: str,
) -> None:
    options = SimpleNamespace(
        iso=True,
        cov_context=None,
        cov_append=False,
        cov_config=False,
    )
    setattr(options, option, value)
    config = SimpleNamespace(
        known_args_namespace=options,
        rootpath=plugin_config.rootpath,
    )

    with pytest.raises(pytest.UsageError, match=message):
        _run_early_hook(cast("pytest.Config", config))


def test_early_validation_rejects_invalid_project_config(
    write_plugin_project: WriteTestTree[Path],
) -> None:
    project = write_plugin_project(("pyproject.toml", _UNKNOWN_CONFIG))
    config = SimpleNamespace(
        known_args_namespace=SimpleNamespace(iso=True),
        rootpath=project,
    )

    with pytest.raises(
        pytest.UsageError,
        match=r"Unknown \[tool\.coverage-isolate\] setting",
    ):
        _run_early_hook(cast("pytest.Config", config))


def test_early_validation_reports_coverage_config_error(
    plugin_config: PluginConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = SimpleNamespace(
        known_args_namespace=SimpleNamespace(iso=True, cov_config=True),
        rootpath=plugin_config.rootpath,
    )

    def fail_to_load_coverage_config(*, config_file: bool) -> None:
        raise coverage_contexts.coverage.CoverageException(str(config_file))

    monkeypatch.setattr(
        coverage_contexts.coverage,
        "Coverage",
        fail_to_load_coverage_config,
    )

    with pytest.raises(
        pytest.UsageError,
        match="Could not inspect coverage configuration",
    ):
        _run_early_hook(cast("pytest.Config", config))


def test_early_validation_rejects_dynamic_context(
    plugin_config: PluginConfig,
    write_plugin_project: WriteTestTree[Path],
) -> None:
    project = write_plugin_project((".coveragerc", _DYNAMIC_CONTEXT_CONFIG))
    config = SimpleNamespace(
        known_args_namespace=SimpleNamespace(
            iso=True,
            cov_config=str(project / ".coveragerc"),
        ),
        rootpath=plugin_config.rootpath,
    )

    with pytest.raises(pytest.UsageError, match="run:dynamic_context"):
        _run_early_hook(cast("pytest.Config", config))


def test_iso_accepts_valid_project_configuration(plugin_config: PluginConfig) -> None:
    pytest_configure(plugin_config)


def test_iso_rejects_pytest_cov_context_in_process(plugin_config: PluginConfig) -> None:
    plugin_config.cov_context = "test"

    with pytest.raises(pytest.UsageError, match=r"pytest-cov's --cov-context"):
        pytest_configure(plugin_config)


def test_iso_rejects_appended_coverage_in_process(plugin_config: PluginConfig) -> None:
    plugin_config.cov_append = True

    with pytest.raises(pytest.UsageError, match="cannot be combined with --cov-append"):
        pytest_configure(plugin_config)


def test_iso_rejects_coverage_dynamic_context_in_process(
    plugin_config: PluginConfig,
    write_plugin_project: WriteTestTree[Path],
) -> None:
    project = write_plugin_project((".coveragerc", _DYNAMIC_CONTEXT_CONFIG))
    plugin_config.cov_config = str(project / ".coveragerc")

    with pytest.raises(pytest.UsageError, match=r"run:dynamic_context"):
        pytest_configure(plugin_config)


def test_iso_reports_coverage_configuration_inspection_error(
    plugin_config: PluginConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_to_load_coverage_config(*, config_file: str) -> None:
        raise coverage_contexts.coverage.CoverageException(config_file)

    monkeypatch.setattr(
        coverage_contexts.coverage,
        "Coverage",
        fail_to_load_coverage_config,
    )
    with pytest.raises(
        pytest.UsageError,
        match=r"Could not inspect coverage configuration",
    ):
        pytest_configure(plugin_config)


def test_iso_reports_invalid_project_configuration(
    write_plugin_project: WriteTestTree[Path],
) -> None:
    project = write_plugin_project(("pyproject.toml", _UNKNOWN_CONFIG))
    with pytest.raises(
        pytest.UsageError,
        match=r"Unknown \[tool\.coverage-isolate\] setting",
    ):
        pytest_configure(PluginConfig(project))


@pytest.mark.parametrize(
    ("reports", "arguments", "expected_reports", "expected_args"),
    [
        (
            {"term": None},
            ["--cov-report", "term"],
            {"": None},
            ["--cov-fail-under=0", "--cov-report="],
        ),
        (
            {"term-missing": None, "xml": None},
            ["--cov-report=term-missing", "--cov-report=xml"],
            {"xml": None},
            ["--cov-report=xml", "--cov-fail-under=0"],
        ),
        (
            {"xml": None},
            ["--cov-report", "xml"],
            {"xml": None},
            ["--cov-report", "xml", "--cov-fail-under=0"],
        ),
        (
            {"": None},
            ["--cov-report="],
            {"": None},
            ["--cov-report=", "--cov-fail-under=0"],
        ),
    ],
)
def test_early_options_remove_only_terminal_coverage_reports(
    monkeypatch: pytest.MonkeyPatch,
    reports: dict[str, str | None],
    arguments: list[str],
    expected_reports: dict[str, str | None],
    expected_args: list[str],
) -> None:
    early_config = SimpleNamespace(
        known_args_namespace=SimpleNamespace(
            iso=True,
            cov_source=["src"],
            cov_fail_under=0.0,
            cov_report=reports,
        ),
        stash=pytest.Stash(),
    )

    def validate(_config: pytest.Config) -> str:
        return "ctrace"

    monkeypatch.setattr(plugin_options, "_validate_early_options", validate)

    hook = pytest_load_initial_conftests(cast("pytest.Config", early_config), arguments)
    next(hook)

    assert early_config.known_args_namespace.cov_report == expected_reports
    assert arguments == expected_args


@pytest.mark.parametrize("iso", [True, False])
def test_collection_context_starts_only_for_isolation(
    monkeypatch: pytest.MonkeyPatch,
    iso: bool,
) -> None:
    early_config = SimpleNamespace(known_args_namespace=SimpleNamespace(iso=iso))
    started: list[bool] = []
    monkeypatch.setattr(
        coverage_contexts,
        "start_collection",
        lambda: started.append(True),
    )

    plugin.pytest_start_collection_context(cast("pytest.Config", early_config))

    assert started == ([True] if iso else [])
