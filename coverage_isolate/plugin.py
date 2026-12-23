"""pytest command-line options for coverage-isolate."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, cast

import coverage
import pytest

from coverage_isolate.plugin_ import config as plugin_config
from coverage_isolate.plugin_ import contexts
from coverage_isolate.plugin_ import selection as plugin_selection
from coverage_isolate.plugin_.state import (
    COLLECTION_SOURCES_KEY,
    CONTEXTS_KEY,
    DEFAULT_DATA_FILE_KEY,
    EXECUTED_CONTEXTS_KEY,
    SOURCE_TESTS_KEY,
)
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
    worker = bool(os.environ.get("PYTEST_XDIST_WORKER"))
    if worker:
        # pytest-cov starts before xdist identifies the worker. Only the controller
        # may erase the shared data files during this early initialization.
        options.cov_append = True
    try:
        yield
    finally:
        if worker:
            options.cov_append = False


@pytest.hookimpl(specname="pytest_load_initial_conftests")
def pytest_start_collection_context(early_config: pytest.Config) -> None:
    """Start the collection context after pytest-cov, before initial conftests."""
    if getattr(early_config.known_args_namespace, "iso", False) and (
        not getattr(early_config.known_args_namespace, "numprocesses", None)
        or os.environ.get("PYTEST_XDIST_WORKER")
    ):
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
    if session.config.getoption("iso") and hasattr(session.config, "workerinput"):
        contexts.start_collection()


@pytest.hookimpl(specname="pytest_sessionstart", tryfirst=True)
def pytest_save_worker_initial_coverage(session: pytest.Session) -> None:
    """Preserve worker conftest imports before pytest-cov starts worker tracing."""
    if not session.config.getoption("iso") or not hasattr(
        session.config,
        "workerinput",
    ):
        return
    cov = coverage.Coverage.current()
    if cov is not None:
        cov.stop()
        cov.save()


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session: pytest.Session) -> None:
    """Validate contexts and report after pytest-cov combines data."""
    if not session.config.getoption("iso"):
        return
    workeroutput = getattr(session.config, "workeroutput", None)
    if isinstance(workeroutput, dict):
        stash = session.config.stash
        workeroutput["coverage_isolate"] = {
            "sources": {
                str(source): [str(path) for path in paths]
                for source, paths in stash.get(
                    SOURCE_TESTS_KEY,
                    dict[Path, tuple[Path, ...]](),
                ).items()
            },
            "imported": [
                str(path)
                for path in stash.get(COLLECTION_SOURCES_KEY, frozenset[Path]())
            ],
            "executed": list(stash.get(EXECUTED_CONTEXTS_KEY, set[str]())),
            "contexts": list(stash.get(CONTEXTS_KEY, set[str]())),
        }
        return
    finish_session(session)


class WorkerNode(Protocol):
    """The xdist worker information needed for aggregation."""

    config: pytest.Config
    workeroutput: dict[str, object]


@pytest.hookimpl(optionalhook=True)
def pytest_testnodedown(node: WorkerNode, error: object) -> None:
    """Gather worker collection and execution state for the combined report."""
    del error
    payload = getattr(node, "workeroutput", {}).get("coverage_isolate")
    if not isinstance(payload, dict):
        return
    data = cast("dict[str, object]", payload)
    stash = node.config.stash
    mappings = stash.get(SOURCE_TESTS_KEY, dict[Path, tuple[Path, ...]]())
    for source, paths in cast("dict[str, list[str]]", data["sources"]).items():
        key = Path(source)
        mappings[key] = tuple(
            sorted(set(mappings.get(key, ())) | {Path(p) for p in paths}),
        )
    stash[SOURCE_TESTS_KEY] = mappings
    imported = {Path(p) for p in cast("list[str]", data["imported"])}
    stash[COLLECTION_SOURCES_KEY] = (
        stash.get(COLLECTION_SOURCES_KEY, frozenset[Path]()) | imported
    )
    stash[EXECUTED_CONTEXTS_KEY].update(cast("list[str]", data["executed"]))
    stash[CONTEXTS_KEY].update(cast("list[str]", data["contexts"]))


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
