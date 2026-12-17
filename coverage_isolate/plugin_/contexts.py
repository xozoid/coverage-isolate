"""Manage coverage contexts for pytest test files."""

from __future__ import annotations

from typing import TYPE_CHECKING

import coverage
import pytest

from coverage_isolate.plugin_.state import CONTEXTS_KEY, COVERAGE_KEY

if TYPE_CHECKING:
    from collections.abc import Generator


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
    if missing:
        reporter = session.config.pluginmanager.get_plugin("terminalreporter")
        if reporter is not None:
            reporter.write_line(
                "WARNING: --iso could not verify coverage contexts for: "
                f"{', '.join(missing)}. These tests may not execute measured code, "
                "or coverage collection may be incomplete.",
                yellow=True,
            )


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
