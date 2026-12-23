"""Manage coverage contexts for pytest test files."""

from __future__ import annotations

import sys
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, cast

import coverage
import pytest

from coverage_isolate.plugin_.state import (
    COLLECTION_CONTEXT,
    COLLECTION_SOURCES_KEY,
    CONTEXTS_KEY,
    COVERAGE_KEY,
    EXECUTED_CONTEXTS_KEY,
    SOURCE_TESTS_KEY,
)

if TYPE_CHECKING:
    from collections.abc import Generator


def start_collection() -> None:
    """Attribute imports before and during collection to a distinct context."""
    cov = coverage.Coverage.current()
    if cov is not None:
        cov.switch_context(COLLECTION_CONTEXT)


def finish_collection(session: pytest.Session) -> None:
    """Record successfully imported modules and end the collection context."""
    cov = session.config.stash.get(COVERAGE_KEY, None)
    if cov is None:
        return
    cov.switch_context("")
    session.config.stash[COLLECTION_SOURCES_KEY] = frozenset(
        Path(filename).resolve()
        for module in cast("tuple[object, ...]", tuple(sys.modules.values()))
        if isinstance(module, ModuleType)
        if isinstance(filename := vars(module).get("__file__"), str)
    )


def start_session(session: pytest.Session) -> None:
    """Validate active coverage and initialize per-session isolation state.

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
    session.config.stash[EXECUTED_CONTEXTS_KEY] = set()


def warn_missing_contexts(
    session: pytest.Session,
    cov: coverage.Coverage,
    contexts: set[str],
) -> None:
    """Warn when a collected test file has no recorded coverage context."""
    missing: list[str] = []
    if contexts:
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
    missing = _relevant_missing_contexts(session, missing)
    if missing:
        reporter = session.config.pluginmanager.get_plugin("terminalreporter")
        if reporter is not None:
            reporter.write_line(
                "WARNING: --iso could not verify coverage contexts for: "
                f"{', '.join(missing)}. These tests may not execute measured code, "
                "or coverage collection may be incomplete.",
                yellow=True,
            )


def _relevant_missing_contexts(
    session: pytest.Session,
    missing: list[str],
) -> list[str]:
    """Keep warnings for mapped files that lack usable collection coverage.

    Returns:
        Missing contexts that could affect an isolated source report.
    """
    mappings = session.config.stash.get(SOURCE_TESTS_KEY, None)
    if mappings is None:
        return missing
    sources_by_context: dict[str, set[Path]] = {}
    for source, test_files in mappings.items():
        for test_file in test_files:
            context = _path_context(test_file, session.config.rootpath)
            sources_by_context.setdefault(context, set()).add(source)
    imported = session.config.stash.get(COLLECTION_SOURCES_KEY, frozenset[Path]())
    executed = session.config.stash.get(EXECUTED_CONTEXTS_KEY, set[str]())
    return [
        context
        for context in missing
        if context in sources_by_context
        and not (context in executed and sources_by_context[context] <= imported)
    ]


def record_test_call(item: pytest.Item, report: pytest.TestReport) -> None:
    """Record test files that actually ran a test call."""
    if report.when != "call" or report.skipped:
        return
    if EXECUTED_CONTEXTS_KEY in item.config.stash:
        item.config.stash[EXECUTED_CONTEXTS_KEY].add(_item_context(item))


def _item_context(item: pytest.Item) -> str:
    """Return the coverage context name for an item.

    Returns:
        A project-relative or absolute test-file path.
    """
    return _path_context(item.path, item.config.rootpath)


def _path_context(path: Path, root: Path) -> str:
    """Return a test path relative to the project where possible.

    Returns:
        A project-relative or absolute test-file path.
    """
    resolved_path = path.resolve()
    try:
        return resolved_path.relative_to(root.resolve()).as_posix()
    except ValueError:
        return resolved_path.as_posix()


def run_test_in_context(item: pytest.Item) -> Generator[None, None, None]:
    """Run one test item's protocol under its test-file coverage context.

    Raises:
        pytest.UsageError: If isolation is enabled without active coverage.
    """
    if not item.config.getoption("iso"):
        yield
        return

    cov = coverage.Coverage.current()
    if cov is None:
        msg = "--iso requires active coverage; use pytest-cov's --cov option"
        raise pytest.UsageError(msg)

    context = _item_context(item)
    if CONTEXTS_KEY in item.config.stash:
        item.config.stash[CONTEXTS_KEY].add(context)
    try:
        cov.switch_context(context)
        yield
    finally:
        cov.switch_context("")
