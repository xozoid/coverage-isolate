"""Validate and prepare pytest isolation options."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Protocol, cast

import coverage
import pytest

import coverage_isolate.exceptions as exc
from coverage_isolate.config import load_config
from coverage_isolate.plugin_.state import DEFAULT_DATA_FILE_KEY, THRESHOLD_KEY

if TYPE_CHECKING:
    from pathlib import Path


class PluginConfig(Protocol):
    """The configuration methods needed by this plugin."""

    def getoption(self, name: str, default: object = ...) -> object:
        """Get a pytest option or its default."""
        ...

    @property
    def rootpath(self) -> Path:
        """The pytest project root."""
        ...


class _CovOptions(Protocol):
    """The pytest-cov option modified during early initialization."""

    cov_fail_under: float | None
    cov_report: dict[str, str | None]


def configure_early(early_config: pytest.Config, args: list[str]) -> None:
    """Prepare coverage options and validate isolation before coverage starts.

    Raises:
        pytest.UsageError: If coverage settings conflict with isolation.
    """
    options = early_config.known_args_namespace
    if not getattr(options, "cov_source", None):
        separator = args.index("--") if "--" in args else len(args)
        args.insert(separator, "--cov")
        options.cov_source = [True]
    configured_core = _validate_early_options(early_config)
    config_file = cast("str | bool", getattr(options, "cov_config", True))
    cov = coverage.Coverage(config_file=config_file)
    if "COVERAGE_FILE" not in os.environ and cov.config.data_file == ".coverage":
        os.environ["COVERAGE_FILE"] = str(early_config.rootpath / ".coverage-isolate")
        early_config.stash[DEFAULT_DATA_FILE_KEY] = True
    configured_threshold = getattr(options, "cov_fail_under", None)
    if configured_threshold is None:
        config_file = cast("str | bool", getattr(options, "cov_config", True))
        configured_threshold = coverage.Coverage(
            config_file=config_file,
        ).get_option("report:fail_under")
    if isinstance(configured_threshold, (float, int)):
        early_config.stash[THRESHOLD_KEY] = float(configured_threshold)
    else:
        early_config.stash[THRESHOLD_KEY] = None
    _disable_pytest_cov_aggregate_threshold(args, cast("_CovOptions", options))
    _disable_pytest_cov_terminal_report(args, cast("_CovOptions", options))
    selected_core = os.environ.get("COVERAGE_CORE", configured_core)
    if selected_core == "sysmon":
        msg = (
            "--iso cannot use coverage.py's sysmon core: it can omit test-file "
            "contexts; select the ctrace core with COVERAGE_CORE=ctrace"
        )
        raise pytest.UsageError(msg)
    if selected_core is None:
        os.environ["COVERAGE_CORE"] = "ctrace"


def _disable_pytest_cov_aggregate_threshold(
    args: list[str],
    options: _CovOptions,
) -> None:
    """Disable pytest-cov's aggregate threshold while preserving per-file policy."""
    filtered: list[str] = []
    separator = args.index("--") if "--" in args else len(args)
    skip_value = False
    for argument in args[:separator]:
        if skip_value:
            skip_value = False
            continue
        if argument == "--cov-fail-under":
            skip_value = True
            continue
        if argument.startswith("--cov-fail-under="):
            continue
        filtered.append(argument)
    filtered.append("--cov-fail-under=0")
    filtered.extend(args[separator:])
    args[:] = filtered
    options.cov_fail_under = 0.0


def _disable_pytest_cov_terminal_report(args: list[str], options: _CovOptions) -> None:
    """Suppress aggregate terminal output while preserving other report types."""
    configured_reports = cast(
        "dict[str, str | None]",
        getattr(options, "cov_report", {}) or {},
    )
    reports: dict[str, str | None] = {
        name: value
        for name, value in configured_reports.items()
        if name not in {"term", "term-missing"}
    }
    separator = args.index("--") if "--" in args else len(args)
    filtered: list[str] = []
    index = 0
    while index < separator:
        argument = args[index]
        if argument == "--cov-report" and index + 1 < separator:
            if args[index + 1].split(":", 1)[0] in {"term", "term-missing"}:
                index += 2
                continue
        elif argument.startswith("--cov-report="):
            value = argument.removeprefix("--cov-report=")
            if value.split(":", 1)[0] in {"term", "term-missing"}:
                index += 1
                continue
        filtered.append(argument)
        index += 1
    if not reports:
        reports = {"": None}
        filtered.append("--cov-report=")
    filtered.extend(args[separator:])
    args[:] = filtered
    options.cov_report = reports


def _validate_early_options(config: pytest.Config) -> str | None:
    """Reject isolation settings before pytest-cov can erase prior data.

    Returns:
        The configured coverage core, if one was selected.

    Raises:
        pytest.UsageError: If coverage settings conflict with isolation.
    """
    options = config.known_args_namespace
    try:
        load_config(config.rootpath)
    except exc.ConfigurationError as error:
        raise pytest.UsageError(str(error)) from error
    if getattr(options, "cov_context", None):
        msg = "--iso cannot be combined with pytest-cov's --cov-context"
        raise pytest.UsageError(msg)
    if getattr(options, "cov_append", False):
        msg = (
            "--iso cannot be combined with --cov-append: existing coverage "
            "contexts cannot validate the current test run"
        )
        raise pytest.UsageError(msg)
    try:
        config_file = cast("str | bool", getattr(options, "cov_config", True))
        cov = coverage.Coverage(config_file=config_file)
        dynamic_context = cov.get_option("run:dynamic_context")
        configured_core_value = getattr(cov.config, "core", None)
        configured_core = (
            configured_core_value if isinstance(configured_core_value, str) else None
        )
    except (coverage.CoverageException, TypeError) as error:
        msg = f"Could not inspect coverage configuration: {error}"
        raise pytest.UsageError(msg) from error
    if dynamic_context:
        msg = (
            "--iso cannot be combined with coverage.py's run:dynamic_context; "
            "disable that setting to use test-file contexts"
        )
        raise pytest.UsageError(msg)
    return configured_core


def validate_options(config: PluginConfig) -> None:
    """Validate the isolation options and their coverage configuration.

    Raises:
        pytest.UsageError: If isolation options conflict with coverage settings.
    """
    iso_enabled = config.getoption("iso")
    iso_sources = config.getoption("iso_source")
    if iso_sources and not iso_enabled:
        msg = "--iso-source requires --iso"
        raise pytest.UsageError(msg)
    if iso_enabled:
        try:
            load_config(config.rootpath)
        except exc.ConfigurationError as error:
            raise pytest.UsageError(str(error)) from error
        if config.getoption("cov_context", None):
            msg = "--iso cannot be combined with pytest-cov's --cov-context"
            raise pytest.UsageError(msg)
        if config.getoption("cov_append", default=False):
            msg = (
                "--iso cannot be combined with --cov-append: existing coverage "
                "contexts cannot validate the current test run"
            )
            raise pytest.UsageError(msg)
        try:
            config_file = cast(
                "str | bool",
                config.getoption("cov_config", default=True),
            )
            cov = coverage.Coverage(config_file=config_file)
            dynamic_context = cov.get_option("run:dynamic_context")
        except (coverage.CoverageException, TypeError) as error:
            msg = f"Could not inspect coverage configuration: {error}"
            raise pytest.UsageError(msg) from error
        if dynamic_context:
            msg = (
                "--iso cannot be combined with coverage.py's run:dynamic_context; "
                "disable that setting to use test-file contexts"
            )
            raise pytest.UsageError(msg)
