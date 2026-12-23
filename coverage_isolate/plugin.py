"""pytest command-line options for coverage-isolate."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import pytest

from coverage_isolate.plugin_ import config as plugin_config
from coverage_isolate.plugin_ import contexts
from coverage_isolate.plugin_ import selection as plugin_selection
from coverage_isolate.plugin_.state import DEFAULT_DATA_FILE_KEY
from coverage_isolate.reporting import finish_session

if TYPE_CHECKING:
    from collections.abc import Generator

    from pluggy import Result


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
    """
    options = early_config.known_args_namespace
    if not getattr(options, "iso", False):
        yield
        return
    plugin_selection.select_source_arguments(early_config, args)
    plugin_config.configure_early(early_config, args)
    yield


@pytest.hookimpl(specname="pytest_load_initial_conftests")
def pytest_start_collection_context(early_config: pytest.Config) -> None:
    """Start the collection context after pytest-cov, before initial conftests."""
    if getattr(early_config.known_args_namespace, "iso", False):
        contexts.start_collection()


def pytest_configure(config: plugin_config.PluginConfig) -> None:
    """Validate pytest options."""
    plugin_config.validate_options(config)


def pytest_unconfigure(config: pytest.Config) -> None:
    """Restore the environment after selecting the isolated data file."""
    if config.stash.get(DEFAULT_DATA_FILE_KEY, False):
        os.environ.pop("COVERAGE_FILE", None)


@pytest.hookimpl(trylast=True)
def pytest_collection_finish(session: pytest.Session) -> None:
    """Resolve source mappings to the test files collected by pytest."""
    if session.config.getoption("iso"):
        contexts.finish_collection(session)
    plugin_selection.finish_collection(session)


@pytest.hookimpl(trylast=True)
def pytest_sessionstart(session: pytest.Session) -> None:
    """Reject coverage cores that cannot reliably attribute shared lines."""
    contexts.start_session(session)


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session: pytest.Session) -> None:
    """Validate contexts and report after pytest-cov combines data."""
    finish_session(session)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(
    item: pytest.Item,
    nextitem: pytest.Item | None,
) -> Generator[None, None, None]:
    """Attribute a test item's protocol to its test-file context.

    Yields:
        Control to pytest for the test item's protocol.
    """
    del nextitem
    yield from contexts.run_test_in_context(item)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item,
    call: pytest.CallInfo[None],
) -> Generator[None, Result[pytest.TestReport], None]:
    """Record test calls that ran even if they executed only import-time code.

    Yields:
        Control to pytest's test report hooks.
    """
    del call
    outcome = yield
    contexts.record_test_call(item, outcome.get_result())
