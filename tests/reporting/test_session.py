"""Tests for isolated coverage session reporting."""

from __future__ import annotations

import sys
from types import SimpleNamespace
from typing import TYPE_CHECKING, NamedTuple, cast

import pytest
from coverage import Coverage as CoverageType
from coverage import CoverageData

from coverage_isolate.exceptions import CoverageReportError
from coverage_isolate.plugin_ import contexts as coverage_contexts
from coverage_isolate.plugin_ import state as plugin_state
from coverage_isolate.reporting import CoverageReport
from coverage_isolate.reporting import session as reporting_session
from tests.plugin.conftest import PluginConfig

pytestmark = pytest.mark.usefixtures("use_ctrace_core")

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from coverage_isolate.reporting.models import CollectionInfo
    from tests.helpers import TreePaths, WriteTestTree


@pytest.fixture
def use_ctrace_core(monkeypatch: pytest.MonkeyPatch) -> None:
    """Use reliable context switching for coverage datasets in these tests."""
    monkeypatch.setenv("COVERAGE_CORE", "ctrace")


@pytest.fixture
def plugin_config(write_test_tree: WriteTestTree[TreePaths]) -> PluginConfig:
    """Provide a minimal configuration rooted in a temporary project.

    Returns:
        The test plugin configuration.
    """
    return PluginConfig(write_test_tree().root)


class SessionFinishSetup(NamedTuple):
    """Session and coverage data for finish-hook tests."""

    session: pytest.Session
    data: CoverageData


@pytest.fixture
def session_finish_setup(plugin_config: PluginConfig) -> SessionFinishSetup:
    """Provide a session and a real coverage data file for finish-hook tests.

    Returns:
        The session and its measured contexts.
    """
    data_file = str(plugin_config.rootpath / ".coverage")
    cov = CoverageType(data_file=data_file, config_file=False)
    plugin_config.stash[plugin_state.COVERAGE_KEY] = cov
    session = cast(
        "pytest.Session",
        SimpleNamespace(config=plugin_config, exitstatus=pytest.ExitCode.OK),
    )
    return SessionFinishSetup(session, CoverageData(basename=data_file))


@pytest.mark.parametrize("has_coverage", [True, False])
def test_sessionfinish_ignores_runs_without_contexts(
    plugin_config: PluginConfig,
    has_coverage: bool,
) -> None:
    if has_coverage:
        plugin_config.stash[plugin_state.COVERAGE_KEY] = cast("CoverageType", object())
    session = SimpleNamespace(config=plugin_config, exitstatus=pytest.ExitCode.OK)

    reporting_session.finish_session(cast("pytest.Session", session))

    assert session.exitstatus == pytest.ExitCode.OK


def test_sessionfinish_accepts_a_recorded_test_file_context(
    plugin_config: PluginConfig,
    session_finish_setup: SessionFinishSetup,
) -> None:
    session, data = session_finish_setup
    expected = "tests/test_sample.py"
    plugin_config.stash[plugin_state.CONTEXTS_KEY] = {expected}
    data.set_context(expected)
    data.add_lines({"measured.py": {1}})
    data.write()

    reporting_session.finish_session(session)

    assert session.exitstatus == pytest.ExitCode.OK


@pytest.mark.parametrize(
    ("passed", "has_reporter", "initial_status"),
    [
        (True, True, pytest.ExitCode.OK),
        (False, True, pytest.ExitCode.OK),
        (False, False, pytest.ExitCode.TESTS_FAILED),
    ],
)
def test_sessionfinish_reports_isolated_coverage(
    plugin_config: PluginConfig,
    session_finish_setup: SessionFinishSetup,
    monkeypatch: pytest.MonkeyPatch,
    passed: bool,
    has_reporter: bool,
    initial_status: pytest.ExitCode,
) -> None:
    session, _data = session_finish_setup
    session.exitstatus = initial_status
    source = plugin_config.rootpath / "source.py"
    test_file = plugin_config.rootpath / "tests/test_source.py"
    plugin_config.stash[plugin_state.SOURCE_TESTS_KEY] = {source: (test_file,)}
    plugin_config.stash[plugin_state.THRESHOLD_KEY] = 80.0
    output: list[str] = []

    class ReportCoverage:
        @staticmethod
        def load() -> None:
            pass

        @staticmethod
        def get_option(name: str) -> None:
            assert name == "report:fail_under"

    class TerminalReporter:
        @staticmethod
        def write(message: str) -> None:
            output.append(message)

        @staticmethod
        def write_sep(separator: str, title: str) -> None:
            output.append(f"{separator} {title}")

        @staticmethod
        def write_line(message: str, *, red: bool = False) -> None:
            del red
            output.append(message)

    reporter = TerminalReporter()

    class PluginManager:
        @staticmethod
        def get_plugin(name: str) -> TerminalReporter | None:
            assert name == "terminalreporter"
            return reporter if has_reporter else None

    plugin_config.pluginmanager = PluginManager()

    def make_report_coverage(
        *,
        data_file: str,
        config_file: str | bool,
    ) -> ReportCoverage:
        del data_file, config_file
        return ReportCoverage()

    monkeypatch.setattr(coverage_contexts.coverage, "Coverage", make_report_coverage)

    def analyze(
        _cov: CoverageType,
        _source_tests: Mapping[Path, Sequence[Path]],
        _project_root: Path,
        *,
        threshold: float | None = None,
        collection: CollectionInfo | None = None,
    ) -> CoverageReport:
        return CoverageReport(
            (),
            passed,
            threshold,
            2,
            collection.sources if collection else frozenset(),
        )

    monkeypatch.setattr(reporting_session, "analyze_coverage", analyze)

    def format_report(
        _cov: CoverageType,
        _report: CoverageReport,
        *,
        config_file: str | bool,
    ) -> str:
        del config_file
        return "table"

    monkeypatch.setattr(reporting_session, "format_terminal_report", format_report)

    reporting_session.finish_session(session)

    expected_status = (
        pytest.ExitCode.TESTS_FAILED
        if not passed and initial_status == pytest.ExitCode.OK
        else initial_status
    )
    assert session.exitstatus == expected_status
    version = sys.version_info
    heading = (
        f"_ coverage: platform {sys.platform}, python "
        f"{version.major}.{version.minor}.{version.micro}-"
        f"{version.releaselevel}-{version.serial}"
    )
    assert output == (["= tests coverage", heading, "table"] if has_reporter else [])


@pytest.mark.parametrize(
    ("has_reporter", "initial_status"),
    [
        (True, pytest.ExitCode.OK),
        (False, pytest.ExitCode.INTERRUPTED),
    ],
)
def test_sessionfinish_reports_analysis_error(
    plugin_config: PluginConfig,
    session_finish_setup: SessionFinishSetup,
    monkeypatch: pytest.MonkeyPatch,
    has_reporter: bool,
    initial_status: pytest.ExitCode,
) -> None:
    session, _data = session_finish_setup
    session.exitstatus = initial_status
    source = plugin_config.rootpath / "source.py"
    test_file = plugin_config.rootpath / "tests/test_source.py"
    plugin_config.stash[plugin_state.SOURCE_TESTS_KEY] = {source: (test_file,)}
    output: list[str] = []

    class ReportCoverage:
        @staticmethod
        def load() -> None:
            pass

    class TerminalReporter:
        @staticmethod
        def write_line(message: str, *, red: bool = False) -> None:
            del red
            output.append(message)

    reporter = TerminalReporter()

    class PluginManager:
        @staticmethod
        def get_plugin(name: str) -> TerminalReporter | None:
            assert name == "terminalreporter"
            return reporter if has_reporter else None

    plugin_config.pluginmanager = PluginManager()

    def make_report_coverage(
        *,
        data_file: str,
        config_file: str | bool,
    ) -> ReportCoverage:
        del data_file, config_file
        return ReportCoverage()

    def fail_analysis(
        _cov: CoverageType,
        _source_tests: Mapping[Path, Sequence[Path]],
        _project_root: Path,
        *,
        threshold: float | None = None,
        collection: CollectionInfo | None = None,
    ) -> CoverageReport:
        del threshold, collection
        msg = "report failed"
        raise CoverageReportError(msg)

    monkeypatch.setattr(coverage_contexts.coverage, "Coverage", make_report_coverage)
    monkeypatch.setattr(reporting_session, "analyze_coverage", fail_analysis)

    reporting_session.finish_session(session)

    expected_status = (
        pytest.ExitCode.TESTS_FAILED
        if initial_status == pytest.ExitCode.OK
        else initial_status
    )
    assert session.exitstatus == expected_status
    assert output == (["ERROR: report failed"] if has_reporter else [])


def test_sessionfinish_requires_static_and_test_context(
    plugin_config: PluginConfig,
    session_finish_setup: SessionFinishSetup,
) -> None:
    session, data = session_finish_setup
    cov = plugin_config.stash[plugin_state.COVERAGE_KEY]
    cov.config.context = "test_sample.py"
    expected = "test_sample.py"
    plugin_config.stash[plugin_state.CONTEXTS_KEY] = {expected}
    data.set_context("test_sample.py")
    data.add_lines({"measured.py": {1}})
    data.write()
    messages: list[str] = []

    class TerminalReporter:
        @staticmethod
        def write_line(message: str, *, yellow: bool) -> None:
            assert yellow
            messages.append(message)

    class PluginManager:
        @staticmethod
        def get_plugin(name: str) -> TerminalReporter:
            assert name == "terminalreporter"
            return TerminalReporter()

    plugin_config.pluginmanager = PluginManager()

    reporting_session.finish_session(session)

    assert session.exitstatus == pytest.ExitCode.OK
    assert any("could not verify coverage contexts" in message for message in messages)


@pytest.mark.parametrize("has_reporter", [True, False])
def test_sessionfinish_warns_when_a_context_has_no_measured_lines(
    plugin_config: PluginConfig,
    session_finish_setup: SessionFinishSetup,
    has_reporter: bool,
) -> None:
    session, data = session_finish_setup
    expected = "tests/test_sample.py"
    plugin_config.stash[plugin_state.CONTEXTS_KEY] = {expected}
    data.set_context(expected)
    data.add_lines({"measured.py": set()})
    data.set_context("unrelated.py")
    data.add_lines({"measured.py": {1}})
    data.write()

    class TerminalReporter:
        messages: list[str]

        def __init__(self) -> None:
            self.messages = []

        def write_line(self, message: str, *, yellow: bool) -> None:
            assert yellow
            self.messages.append(message)

    reporter = TerminalReporter()

    class PluginManager:
        @staticmethod
        def get_plugin(name: str) -> TerminalReporter | None:
            assert name == "terminalreporter"
            return reporter if has_reporter else None

    plugin_config.pluginmanager = PluginManager()

    reporting_session.finish_session(session)

    assert session.exitstatus == pytest.ExitCode.OK
    if has_reporter:
        assert any(
            "could not verify coverage contexts for: tests/test_sample.py" in line
            for line in reporter.messages
        )


def test_missing_context_warning_excludes_irrelevant_and_import_only_tests(
    plugin_config: PluginConfig,
    session_finish_setup: SessionFinishSetup,
) -> None:
    session, data = session_finish_setup
    data.set_context("other")
    data.add_lines({"measured.py": {1}})
    data.write()
    root = plugin_config.rootpath
    imported = root / "imported.py"
    missing_source = root / "missing.py"
    plugin_config.stash[plugin_state.SOURCE_TESTS_KEY] = {
        imported: (root / "tests/import_only.py", root / "tests/not_run.py"),
        missing_source: (root / "tests/missing.py",),
    }
    plugin_config.stash[plugin_state.COLLECTION_SOURCES_KEY] = frozenset({imported})
    plugin_config.stash[plugin_state.EXECUTED_CONTEXTS_KEY] = {
        "tests/import_only.py",
        "tests/missing.py",
        "tests/unmapped.py",
    }
    messages: list[str] = []

    class TerminalReporter:
        @staticmethod
        def write_line(message: str, *, yellow: bool) -> None:
            assert yellow
            messages.append(message)

    class PluginManager:
        @staticmethod
        def get_plugin(name: str) -> TerminalReporter:
            assert name == "terminalreporter"
            return TerminalReporter()

    plugin_config.pluginmanager = PluginManager()
    expected = {
        "tests/import_only.py",
        "tests/not_run.py",
        "tests/missing.py",
        "tests/unmapped.py",
    }

    coverage_contexts.warn_missing_contexts(
        session,
        plugin_config.stash[plugin_state.COVERAGE_KEY],
        expected,
    )

    assert len(messages) == 1
    assert "tests/not_run.py" in messages[0]
    assert "tests/missing.py" in messages[0]
    assert "tests/import_only.py" not in messages[0]
    assert "tests/unmapped.py" not in messages[0]
