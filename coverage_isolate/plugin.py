"""pytest command-line options for coverage-isolate."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Protocol, cast

import coverage
import pytest

import coverage_isolate.exceptions as exc
from coverage_isolate.config import load_config

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path


COVERAGE_KEY = pytest.StashKey[coverage.Coverage]()
CONTEXTS_KEY = pytest.StashKey[set[str]]()


class _Config(Protocol):
    """The configuration methods needed by this plugin."""

    def getoption(self, name: str, default: object = ...) -> object: ...

    @property
    def rootpath(self) -> Path: ...


def pytest_addoption(parser: pytest.Parser) -> None:
    """Register coverage-isolate options with pytest."""
    group = parser.getgroup("coverage-isolate")
    group.addoption(
        "--iso",
        action="store_true",
        default=False,
        help="record coverage in test-file contexts for isolated reporting",
    )
    group.addoption(
        "--iso-source",
        action="append",
        default=[],
        metavar="PATH",
        help="limit isolated coverage to a source path (may be repeated)",
    )


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_load_initial_conftests(
    early_config: pytest.Config,
    args: list[str],
) -> Generator[None, None, None]:
    """Enable pytest-cov before its early coverage initialization hook.

    Yields:
        Control to pytest's initial configuration hooks.

    Raises:
        pytest.UsageError: If isolation selects an unsupported coverage core.
    """
    options = early_config.known_args_namespace
    if not getattr(options, "iso", False):
        yield
        return

    if not getattr(options, "cov_source", None):
        separator = args.index("--") if "--" in args else len(args)
        args.insert(separator, "--cov")
        options.cov_source = [True]
    configured_core = _validate_early_options(early_config)
    selected_core = os.environ.get("COVERAGE_CORE", configured_core)
    if selected_core == "sysmon":
        msg = (
            "--iso cannot use coverage.py's sysmon core: it can omit test-file "
            "contexts; select the ctrace core with COVERAGE_CORE=ctrace"
        )
        raise pytest.UsageError(msg)
    if selected_core is None:
        os.environ["COVERAGE_CORE"] = "ctrace"
    yield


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


def pytest_configure(config: _Config) -> None:
    """Validate pytest options.

    Raises:
        pytest.UsageError: If source paths are given without enabling isolation.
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


@pytest.hookimpl(trylast=True)
def pytest_sessionstart(session: pytest.Session) -> None:
    """Reject coverage cores that cannot reliably attribute shared lines.

    Raises:
        pytest.UsageError: If coverage is inactive or uses an unsupported core.
    """
    if not session.config.getoption("iso"):
        return
    cov = coverage.Coverage.current()
    if cov is None:
        msg = "--iso requires active pytest-cov coverage; remove --no-cov"
        raise pytest.UsageError(msg)
    if dict(cov.sys_info()).get("core") == "SysMonitor":
        msg = (
            "--iso cannot use coverage.py's sysmon core: it can omit test-file "
            "contexts; select the ctrace core with COVERAGE_CORE=ctrace"
        )
        raise pytest.UsageError(msg)
    session.config.stash[COVERAGE_KEY] = cov
    session.config.stash[CONTEXTS_KEY] = set()


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session: pytest.Session) -> None:
    """Warn when test-file contexts cannot be verified in the coverage data."""
    cov = session.config.stash.get(COVERAGE_KEY, None)
    contexts = session.config.stash.get(CONTEXTS_KEY, set[str]())
    if cov is None or not contexts:
        return
    data = coverage.CoverageData(basename=cov.config.data_file)
    data.read()
    # NOTE: Older Coverage.py versions can register contexts without recording any
    # lines.
    measured = {
        context
        for filename in data.measured_files()
        for line_contexts in data.contexts_by_lineno(filename).values()
        for context in line_contexts
    }
    static_context = cov.get_option("run:context")
    missing = sorted(
        expected
        for expected in contexts
        if (f"{static_context}|{expected}" if static_context else expected)
        not in measured
    )
    if missing:
        reporter = session.config.pluginmanager.get_plugin("terminalreporter")
        if reporter is not None:
            reporter.write_line(
                "WARNING: --iso could not verify coverage contexts for: "
                f"{', '.join(missing)}. These tests may not execute measured code, "
                "or coverage collection may be incomplete.",
                yellow=True,
            )


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(
    item: pytest.Item,
    nextitem: pytest.Item | None,
) -> Generator[None, None, None]:
    """Attribute a test item's setup, call, and teardown to its file context.

    Yields:
        Control to pytest for the test item's protocol.

    Raises:
        pytest.UsageError: If isolation is enabled without active coverage.
    """
    del nextitem
    if not item.config.getoption("iso"):
        yield
        return

    cov = coverage.Coverage.current()
    if cov is None:
        msg = "--iso requires active coverage; use pytest-cov's --cov option"
        raise pytest.UsageError(msg)

    resolved_path = item.path.resolve()
    try:
        context = resolved_path.relative_to(item.config.rootpath.resolve()).as_posix()
    except ValueError:
        context = resolved_path.as_posix()
    if CONTEXTS_KEY in item.config.stash:
        item.config.stash[CONTEXTS_KEY].add(context)
    try:
        cov.switch_context(context)
        yield
    finally:
        cov.switch_context("")
