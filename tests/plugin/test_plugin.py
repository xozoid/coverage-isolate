"""Tests for pytest plugin options."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, NamedTuple, cast

import pytest
from coverage import Coverage as CoverageType
from coverage import CoverageData

from coverage_isolate import plugin
from coverage_isolate.plugin import (
    pytest_addoption,
    pytest_configure,
    pytest_load_initial_conftests,
    pytest_runtest_protocol,
    pytest_sessionfinish,
    pytest_sessionstart,
)
from tests.plugin.helpers import run_pytest

pytestmark = pytest.mark.usefixtures("ctrace_core")

if TYPE_CHECKING:
    from tests.helpers import TreePaths, WriteTestTree


_DYNAMIC_CONTEXT_CONFIG = """\
[run]
dynamic_context = test_function
"""
_UNKNOWN_CONFIG = """\
[tool.coverage-isolate]
unknown = true
"""


def _run_early_hook(config: pytest.Config) -> None:
    """Run pytest's early configuration hook once."""
    hook = pytest_load_initial_conftests(config, [])
    next(hook)


@dataclass
class PluginConfig:
    """Minimal pytest configuration for plugin hook tests."""

    rootpath: Path
    iso: bool = True
    iso_source: tuple[str, ...] = ()
    cov_context: str | None = None
    cov_append: bool = False
    cov_config: str | bool = True
    stash: pytest.Stash = field(default_factory=pytest.Stash)
    pluginmanager: object = None

    def getoption(self, name: str, default: object = None) -> object:
        """Return an option or the supplied default."""
        return getattr(self, name, default)


@pytest.fixture
def plugin_config(write_test_tree: WriteTestTree[TreePaths]) -> PluginConfig:
    """Provide a valid project and configuration for isolation.

    Returns:
        The test plugin configuration.
    """
    root = write_test_tree(("pyproject.toml", "[tool.coverage-isolate]")).root
    return PluginConfig(root)


@pytest.fixture
def write_plugin_project(
    write_test_tree: WriteTestTree[TreePaths],
    plugin_config: PluginConfig,
) -> WriteTestTree[Path]:
    """Create a plugin project and return its root.

    Returns:
        A factory that returns the project root.
    """

    def write(
        *files: str | tuple[str, str],
        directories: tuple[str, ...] = (),
    ) -> Path:
        return write_test_tree(*files, directories=directories).root

    return write


@pytest.fixture
def sample_plugin_project(
    write_plugin_project: WriteTestTree[Path],
) -> Path:
    """Create a minimal runnable plugin project.

    Returns:
        The project root.
    """
    return write_plugin_project(
        (
            "test_sample.py",
            """\
def test_sample():
    assert True
""",
        ),
    )


@pytest.fixture
def item(plugin_config: PluginConfig) -> pytest.Item:
    """Provide a test item rooted in the temporary project.

    Returns:
        A minimal pytest item.
    """

    class Item:
        config = plugin_config
        path = plugin_config.rootpath / "tests" / "test_sample.py"

    return cast("pytest.Item", Item())


@pytest.fixture
def contexts(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Capture coverage context changes.

    Returns:
        The recorded context names.
    """
    recorded: list[str] = []

    class Coverage:
        @staticmethod
        def switch_context(context: str) -> None:
            recorded.append(context)

    def current_coverage() -> Coverage:
        return Coverage()

    monkeypatch.setattr(plugin.coverage.Coverage, "current", current_coverage)
    return recorded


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
    plugin_config.stash[plugin.COVERAGE_KEY] = cov
    session = cast(
        "pytest.Session",
        SimpleNamespace(config=plugin_config, exitstatus=pytest.ExitCode.OK),
    )
    return SessionFinishSetup(session, CoverageData(basename=data_file))


def test_pytest_parser_accepts_isolation_options() -> None:
    class Group:
        options: dict[str, dict[str, object]]

        def __init__(self) -> None:
            self.options = {}

        def addoption(self, name: str, **kwargs: object) -> None:
            self.options[name] = kwargs

    class Parser:
        def __init__(self) -> None:
            self.group = Group()

        def getgroup(self, name: str) -> Group:
            assert name == "coverage-isolate"
            return self.group

    parser = Parser()
    pytest_addoption(cast("pytest.Parser", parser))

    assert "--iso" in parser.group.options
    assert "--iso-source" in parser.group.options
    assert parser.group.options["--iso-source"]["action"] == "append"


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
        known_args_namespace=SimpleNamespace(iso=True, cov_source=cov_source),
        rootpath=Path.cwd(),
    )
    args: list[str] = []
    hook = pytest_load_initial_conftests(cast("pytest.Config", early_config), args)

    next(hook)

    assert args == expected_args
    assert early_config.known_args_namespace.cov_source == expected_source


def test_load_initial_conftests_inserts_coverage_before_separator() -> None:
    early_config = SimpleNamespace(
        known_args_namespace=SimpleNamespace(iso=True, cov_source=None),
        rootpath=Path.cwd(),
    )
    args = ["--iso", "--", "test_sample.py"]

    hook = pytest_load_initial_conftests(cast("pytest.Config", early_config), args)
    next(hook)

    assert args == ["--iso", "--cov", "--", "test_sample.py"]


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
        known_args_namespace=SimpleNamespace(iso=True, cov_source=["src"]),
    )
    monkeypatch.delenv("COVERAGE_CORE", raising=False)

    def validate_early_options(_config: pytest.Config) -> str | None:
        return selected_core

    monkeypatch.setattr(
        plugin,
        "_validate_early_options",
        validate_early_options,
    )
    hook = pytest_load_initial_conftests(cast("pytest.Config", early_config), [])

    if raises:
        with pytest.raises(
            pytest.UsageError,
            match=r"cannot use coverage\.py's sysmon",
        ):
            next(hook)
    else:
        next(hook)

    assert os.environ.get("COVERAGE_CORE") == expected_environment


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
        raise plugin.coverage.CoverageException(str(config_file))

    monkeypatch.setattr(plugin.coverage, "Coverage", fail_to_load_coverage_config)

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
        raise plugin.coverage.CoverageException(config_file)

    monkeypatch.setattr(plugin.coverage, "Coverage", fail_to_load_coverage_config)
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


def test_sessionstart_stores_active_coverage_and_contexts(
    plugin_config: PluginConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Coverage:
        config = SimpleNamespace(data_file=".coverage")

        @staticmethod
        def sys_info() -> list[tuple[str, str]]:
            return [("core", "CTracer")]

    monkeypatch.setattr(plugin.coverage.Coverage, "current", Coverage)
    session = SimpleNamespace(config=plugin_config)

    pytest_sessionstart(cast("pytest.Session", session))

    assert plugin.COVERAGE_KEY in plugin_config.stash
    assert plugin_config.stash[plugin.CONTEXTS_KEY] == set()


def test_sessionstart_rejects_sysmon_coverage_engine(
    plugin_config: PluginConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Coverage:
        @staticmethod
        def sys_info() -> list[tuple[str, str]]:
            return [("core", "SysMonitor")]

    monkeypatch.setattr(plugin.coverage.Coverage, "current", Coverage)
    session = SimpleNamespace(config=plugin_config)

    with pytest.raises(
        pytest.UsageError,
        match=r"cannot use coverage.py's sysmon core",
    ):
        pytest_sessionstart(cast("pytest.Session", session))


def test_sessionstart_rejects_inactive_coverage(
    plugin_config: PluginConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(plugin.coverage.Coverage, "current", lambda: None)
    session = SimpleNamespace(config=plugin_config)

    with pytest.raises(pytest.UsageError, match="requires active pytest-cov"):
        pytest_sessionstart(cast("pytest.Session", session))


@pytest.mark.parametrize("has_coverage", [True, False])
def test_sessionfinish_ignores_runs_without_contexts(
    plugin_config: PluginConfig,
    has_coverage: bool,
) -> None:
    if has_coverage:
        plugin_config.stash[plugin.COVERAGE_KEY] = cast("CoverageType", object())
    session = SimpleNamespace(config=plugin_config, exitstatus=pytest.ExitCode.OK)

    pytest_sessionfinish(cast("pytest.Session", session))

    assert session.exitstatus == pytest.ExitCode.OK


def test_sessionstart_does_nothing_when_isolation_is_disabled(
    plugin_config: PluginConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plugin_config.iso = False
    monkeypatch.setattr(
        plugin.coverage.Coverage,
        "current",
        lambda: pytest.fail("coverage should not be queried"),
    )
    session = SimpleNamespace(config=plugin_config)

    pytest_sessionstart(cast("pytest.Session", session))

    assert plugin.COVERAGE_KEY not in plugin_config.stash


def test_runtest_protocol_is_a_noop_when_disabled(
    plugin_config: PluginConfig,
    item: pytest.Item,
) -> None:
    plugin_config.iso = False

    hook = pytest_runtest_protocol(item, None)
    next(hook)
    with pytest.raises(StopIteration):
        next(hook)


def test_runtest_protocol_switches_and_resets_test_file_context(
    item: pytest.Item,
    contexts: list[str],
) -> None:
    hook = pytest_runtest_protocol(item, None)
    next(hook)
    assert contexts == ["tests/test_sample.py"]
    hook.close()
    assert contexts == ["tests/test_sample.py", ""]


def test_runtest_protocol_records_expected_context_for_session_validation(
    item: pytest.Item,
    contexts: list[str],
) -> None:
    item.config.stash[plugin.CONTEXTS_KEY] = set()
    hook = pytest_runtest_protocol(item, None)

    next(hook)
    hook.close()

    assert item.config.stash[plugin.CONTEXTS_KEY] == {"tests/test_sample.py"}


def test_runtest_protocol_uses_absolute_context_outside_root(
    item: pytest.Item,
    contexts: list[str],
) -> None:
    item.path = item.config.rootpath.parent / "external" / "test_sample.py"
    hook = pytest_runtest_protocol(item, None)

    next(hook)

    assert contexts == [item.path.resolve().as_posix()]


def test_runtest_protocol_rejects_missing_coverage(
    item: pytest.Item,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def current_coverage() -> None:
        return None

    monkeypatch.setattr(plugin.coverage.Coverage, "current", current_coverage)
    hook = pytest_runtest_protocol(item, None)
    with pytest.raises(pytest.UsageError, match=r"requires active coverage"):
        next(hook)


def test_runtest_protocol_resets_context_when_test_raises(
    item: pytest.Item,
    contexts: list[str],
) -> None:
    hook = pytest_runtest_protocol(item, None)
    next(hook)
    with pytest.raises(RuntimeError, match="test failure"):
        hook.throw(RuntimeError("test failure"))
    assert contexts == ["tests/test_sample.py", ""]


def test_sessionfinish_accepts_a_recorded_test_file_context(
    plugin_config: PluginConfig,
    session_finish_setup: SessionFinishSetup,
) -> None:
    session, data = session_finish_setup
    expected = "tests/test_sample.py"
    plugin_config.stash[plugin.CONTEXTS_KEY] = {expected}
    data.set_context(expected)
    data.add_lines({"measured.py": {1}})
    data.write()

    pytest_sessionfinish(session)

    assert session.exitstatus == pytest.ExitCode.OK


def test_sessionfinish_requires_static_and_test_context(
    plugin_config: PluginConfig,
    session_finish_setup: SessionFinishSetup,
) -> None:
    session, data = session_finish_setup
    cov = plugin_config.stash[plugin.COVERAGE_KEY]
    cov.config.context = "test_sample.py"
    expected = "test_sample.py"
    plugin_config.stash[plugin.CONTEXTS_KEY] = {expected}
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

    pytest_sessionfinish(session)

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
    plugin_config.stash[plugin.CONTEXTS_KEY] = {expected}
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

    pytest_sessionfinish(session)

    assert session.exitstatus == pytest.ExitCode.OK
    if has_reporter:
        assert any(
            "could not verify coverage contexts for: tests/test_sample.py" in line
            for line in reporter.messages
        )


def test_installed_pytest_plugin_options_appear_in_help(tmp_path: Path) -> None:
    result = run_pytest(tmp_path, "--help")

    assert result.returncode == 0
    assert "--iso" in result.stdout
    assert "--iso-source=PATH" in result.stdout


def test_iso_records_test_file_contexts_with_pytest_cov(
    write_plugin_project: WriteTestTree[Path],
) -> None:
    project = write_plugin_project(
        (
            "tests/test_first.py",
            """\
def test_first():
    assert 1 + 1 == 2
def test_second():
    assert 2 + 2 == 4
""",
        ),
        (
            "tests/test_other.py",
            """\
def test_other():
    assert 3 + 3 == 6
""",
        ),
    )
    result = run_pytest(project, "--iso", "--cov=tests", "--cov-report=")

    assert result.returncode == 0, result.stdout + result.stderr
    data = CoverageData(basename=str(project / ".coverage"))
    data.read()
    contexts = set(data.measured_contexts())
    assert "tests/test_first.py" in contexts
    assert "tests/test_other.py" in contexts
    assert not any(context.startswith("test_") for context in contexts)


def test_iso_starts_coverage(
    sample_plugin_project: Path,
) -> None:
    result = run_pytest(sample_plugin_project, "--iso")

    assert result.returncode == 0, result.stdout + result.stderr
    data = CoverageData(basename=str(sample_plugin_project / ".coverage"))
    data.read()
    assert "test_sample.py" in data.measured_contexts()


def test_iso_rejects_pytest_cov_context_option(plugin_config: PluginConfig) -> None:
    result = run_pytest(plugin_config.rootpath, "--iso", "--cov-context=test")

    assert result.returncode != 0
    assert "cannot be combined" in result.stderr


def test_iso_rejects_cov_context_without_erasing_existing_data(
    sample_plugin_project: Path,
) -> None:
    first = run_pytest(sample_plugin_project, "--iso", "--cov-report=")
    assert first.returncode == 0, first.stdout + first.stderr
    previous_data = (sample_plugin_project / ".coverage").read_bytes()

    result = run_pytest(
        sample_plugin_project,
        "--iso",
        "--cov-context=test",
        "--cov-report=",
    )

    assert result.returncode != 0
    assert "cannot be combined" in result.stderr
    assert (sample_plugin_project / ".coverage").read_bytes() == previous_data


def test_iso_uses_context_capable_core_when_unconfigured(
    sample_plugin_project: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("COVERAGE_CORE", raising=False)

    result = run_pytest(sample_plugin_project, "--iso")

    assert result.returncode == 0, result.stdout + result.stderr


def test_iso_rejects_sysmon_core_before_changing_existing_data(
    sample_plugin_project: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = run_pytest(sample_plugin_project, "--iso", "--cov-report=")
    assert first.returncode == 0, first.stdout + first.stderr
    previous_data = (sample_plugin_project / ".coverage").read_bytes()
    monkeypatch.setenv("COVERAGE_CORE", "sysmon")

    result = run_pytest(sample_plugin_project, "--iso", "--cov-report=")

    assert result.returncode != 0
    assert "cannot use coverage.py's sysmon core" in result.stderr
    assert (sample_plugin_project / ".coverage").read_bytes() == previous_data


def test_iso_supports_options_before_test_selection_separator(
    sample_plugin_project: Path,
) -> None:
    result = run_pytest(sample_plugin_project, "--iso", "--", "test_sample.py")

    assert result.returncode == 0, result.stdout + result.stderr


def test_iso_rejects_coverage_dynamic_context(plugin_config: PluginConfig) -> None:
    tmp_path = plugin_config.rootpath
    (tmp_path / "pyproject.toml").write_text(
        """\
[tool.coverage-isolate]
[tool.coverage.run]
dynamic_context = "test_function"
""",
    )
    result = run_pytest(tmp_path, "--iso", "--cov=tests")

    assert result.returncode != 0
    assert "run:dynamic_context" in result.stderr


def test_iso_rejects_dynamic_context_in_explicit_coverage_config(
    plugin_config: PluginConfig,
    write_plugin_project: WriteTestTree[Path],
) -> None:
    project = write_plugin_project(("alternate.ini", _DYNAMIC_CONTEXT_CONFIG))
    result = run_pytest(project, "--iso", "--cov-config=alternate.ini")

    assert result.returncode != 0
    assert "run:dynamic_context" in result.stderr


def test_iso_rejects_disabled_coverage(plugin_config: PluginConfig) -> None:
    result = run_pytest(plugin_config.rootpath, "--iso", "--no-cov")

    assert result.returncode != 0
    assert "requires active pytest-cov coverage" in result.stderr


def test_iso_warns_about_absent_measured_contexts(
    sample_plugin_project: Path,
    write_plugin_project: WriteTestTree[Path],
) -> None:
    write_plugin_project(("measured.py", "value = 1"))

    result = run_pytest(
        sample_plugin_project,
        "--iso",
        "--cov=measured",
        "--cov-report=",
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "could not verify coverage contexts for: test_sample.py" in result.stdout


def test_iso_reports_each_missing_test_file_context(
    tmp_path: Path,
    data_dir: Path,
) -> None:
    shutil.copytree(
        data_dir / "plugin/iso_reports_each_missing_test_file_context",
        tmp_path,
        dirs_exist_ok=True,
    )
    result = run_pytest(tmp_path, "--iso", "--cov=measured", "--cov-report=")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "could not verify coverage contexts for: test_second.py" in result.stdout
    assert "tests may not execute measured code" in result.stdout.lower()


def test_iso_allows_a_skipped_test_file(
    write_plugin_project: WriteTestTree[Path],
) -> None:
    project = write_plugin_project(
        (
            "measured.py",
            """\
def normalize_name(value: str) -> str:
    words = value.strip().split()
    normalized_words = [word.casefold() for word in words]
    return "-".join(normalized_words)
""",
        ),
        ("pyproject.toml", "[tool.coverage-isolate]"),
        (
            "test_first.py",
            """\
import measured


def test_first() -> None:
    assert measured.normalize_name("  Example Name ") == "example-name"
""",
        ),
        (
            "test_skipped.py",
            """\
import pytest


@pytest.mark.skip(reason="example")
def test_skipped() -> None:
    assert False
""",
        ),
    )
    result = run_pytest(project, "--iso", "--cov=measured", "--cov-report=")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "1 passed, 1 skipped" in result.stdout
    assert "could not verify coverage contexts for: test_skipped.py" in result.stdout


def test_iso_rejects_append_without_changing_existing_data(
    sample_plugin_project: Path,
) -> None:
    tmp_path = sample_plugin_project
    first = run_pytest(tmp_path, "--iso", "--cov-report=")
    assert first.returncode == 0, first.stdout + first.stderr
    previous_data = (tmp_path / ".coverage").read_bytes()

    result = run_pytest(tmp_path, "--iso", "--cov-append", "--cov-report=")

    assert result.returncode != 0
    assert "cannot be combined with --cov-append" in result.stderr
    assert (tmp_path / ".coverage").read_bytes() == previous_data
