"""Pytest session hook for isolated coverage reporting."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import cast

import coverage
import pytest

import coverage_isolate.exceptions as exc
from coverage_isolate.plugin_.contexts import warn_missing_contexts
from coverage_isolate.plugin_.state import (
    COLLECTION_SOURCES_KEY,
    CONTEXTS_KEY,
    COVERAGE_KEY,
    EXECUTED_CONTEXTS_KEY,
    SOURCE_TESTS_KEY,
    THRESHOLD_KEY,
)
from coverage_isolate.reporting.analysis import analyze_coverage
from coverage_isolate.reporting.models import CollectionInfo
from coverage_isolate.reporting.terminal import format_terminal_report


def finish_session(session: pytest.Session) -> None:
    """Validate collected contexts and report after pytest-cov combines data."""
    cov = session.config.stash.get(COVERAGE_KEY, None)
    if cov is None:
        return
    contexts = session.config.stash.get(CONTEXTS_KEY, set[str]())
    warn_missing_contexts(session, cov, contexts)
    _report_isolated_coverage(session, cov)


def _report_isolated_coverage(session: pytest.Session, cov: coverage.Coverage) -> None:
    """Render per-source coverage and preserve pytest's existing failure status."""
    source_tests = session.config.stash.get(
        SOURCE_TESTS_KEY,
        cast("dict[Path, tuple[Path, ...]]", {}),
    )
    if not source_tests:
        return
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    try:
        config_file = cast(
            "str | bool",
            session.config.getoption("cov_config", default=True),
        )
        report_cov = coverage.Coverage(
            data_file=str(cov.config.data_file),
            config_file=config_file,
        )
        report_cov.load()
        report = analyze_coverage(
            report_cov,
            source_tests,
            session.config.rootpath,
            threshold=session.config.stash.get(THRESHOLD_KEY, None),
            collection=CollectionInfo(
                session.config.stash.get(COLLECTION_SOURCES_KEY, frozenset[Path]()),
                frozenset(session.config.stash.get(EXECUTED_CONTEXTS_KEY, set[str]())),
            ),
        )
        formatted = (
            format_terminal_report(report_cov, report, config_file=config_file)
            if reporter is not None
            else None
        )
    except (exc.CoverageReportError, coverage.CoverageException, OSError) as error:
        if reporter is not None:
            reporter.write_line(f"ERROR: {error}", red=True)
        if session.exitstatus == pytest.ExitCode.OK:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED
        return
    if reporter is not None and formatted is not None:
        version = sys.version_info
        reporter.write_sep("=", "tests coverage")
        reporter.write_sep(
            "_",
            f"coverage: platform {sys.platform}, python "
            f"{version.major}.{version.minor}.{version.micro}-"
            f"{version.releaselevel}-{version.serial}",
        )
        reporter.write(formatted)
    if not report.passed and session.exitstatus == pytest.ExitCode.OK:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
