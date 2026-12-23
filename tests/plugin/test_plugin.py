"""Tests for pytest plugin options."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
from coverage import CoverageData

from coverage_isolate import plugin
from coverage_isolate.plugin import (
    pytest_addoption,
)
from tests.plugin.helpers import run_pytest

pytestmark = pytest.mark.usefixtures("ctrace_core")

if TYPE_CHECKING:
    from pathlib import Path

    from tests.helpers import WriteTestTree
    from tests.plugin.conftest import PluginConfig


_DYNAMIC_CONTEXT_CONFIG = """\
[run]
dynamic_context = test_function
"""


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


def test_sessionfinish_delegates_to_reporting(monkeypatch: pytest.MonkeyPatch) -> None:
    session = cast("pytest.Session", object())
    received: list[pytest.Session] = []
    monkeypatch.setattr(plugin, "finish_session", received.append)

    plugin.pytest_sessionfinish(session)

    assert received == [session]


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
            "pyproject.toml",
            """\
[tool.coverage.run]
source = ["measured"]
[tool.coverage-isolate.test-paths]
"measured.py" = "tests"
""",
        ),
        (
            "measured.py",
            """\
def value() -> int:
    return 1
""",
        ),
        (
            "tests/test_first.py",
            """\
import measured


def test_first():
    assert measured.value() == 1
def test_second():
    assert measured.value() == 1
""",
        ),
        (
            "tests/test_other.py",
            """\
import measured


def test_other():
    assert measured.value() == 1
""",
        ),
    )
    result = run_pytest(project, "--iso", "--cov-report=")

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
    write_plugin_project: WriteTestTree[Path],
) -> None:
    project = write_plugin_project(
        (
            "pyproject.toml",
            """\
[tool.coverage.run]
source = ["measured"]
[tool.coverage-isolate.test-paths]
"measured.py" = "test_sample.py"
""",
        ),
        (
            "measured.py",
            "value = 1",
        ),
        (
            "test_sample.py",
            """\
def test_sample() -> None:
    assert True
""",
        ),
    )

    result = run_pytest(
        project,
        "--iso",
        "--cov-report=",
    )

    assert result.returncode == 1, result.stdout + result.stderr
    assert "could not verify coverage contexts for: test_sample.py" in result.stdout


def test_iso_warns_when_executed_test_file_has_no_measured_context(
    write_plugin_project: WriteTestTree[Path],
) -> None:
    project = write_plugin_project(
        (
            "pyproject.toml",
            """\
[tool.coverage.run]
source = ["measured"]
[tool.coverage-isolate.test-paths]
"measured.py" = "tests"
""",
        ),
        (
            "measured.py",
            """\
def summarize(values: list[int]) -> int:
    return sum(values)
""",
        ),
        (
            "tests/test_first.py",
            """\
import measured


def test_first() -> None:
    assert measured.summarize([1]) == 1
""",
        ),
        (
            "tests/test_second.py",
            """\
def test_second() -> None:
    assert 1 + 1 == 2
""",
        ),
    )
    result = run_pytest(project, "--iso", "--cov-report=")

    assert result.returncode == 0, result.stdout + result.stderr
    warning = "could not verify coverage contexts for: tests/test_second.py"
    assert warning in result.stdout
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
        (
            "pyproject.toml",
            """\
[tool.coverage.run]
source = ["measured"]
[tool.coverage-isolate.test-paths]
"measured.py" = "."
""",
        ),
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

    assert result.returncode == 1, result.stdout + result.stderr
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


@pytest.mark.parametrize(
    "flags",
    [(), ("--cov-report=term-missing",), ("--cov-report", "term")],
)
def test_iso_displays_only_isolated_terminal_report(
    sample_plugin_project: Path,
    flags: tuple[str, ...],
) -> None:
    result = run_pytest(sample_plugin_project, "--iso", *flags)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "measured.py" in result.stdout
    assert "Per-file threshold" in result.stdout
    assert result.stdout.count("tests coverage") == 1
    assert result.stdout.count("TOTAL") == 1


def test_iso_preserves_explicit_nonterminal_coverage_reports(
    sample_plugin_project: Path,
) -> None:
    result = run_pytest(sample_plugin_project, "--iso", "--cov-report=xml")

    assert result.returncode == 0, result.stdout + result.stderr
    assert (sample_plugin_project / "coverage.xml").is_file()
    assert "measured.py" in result.stdout
    assert result.stdout.count("TOTAL") == 1


def test_iso_and_cov_use_the_same_terminal_table_format(
    sample_plugin_project: Path,
) -> None:
    standard = run_pytest(sample_plugin_project, "--cov=measured")
    isolated = run_pytest(sample_plugin_project, "--iso")

    assert standard.returncode == 0, standard.stdout + standard.stderr
    assert isolated.returncode == 0, isolated.stdout + isolated.stderr
    standard_lines = standard.stdout.splitlines()
    isolated_lines = isolated.stdout.splitlines()
    standard_header = next(line for line in standard_lines if line.startswith("Name "))
    isolated_header = next(line for line in isolated_lines if line.startswith("Name "))
    standard_heading = next(
        line for line in standard_lines if "coverage: platform " in line
    )
    isolated_heading = next(
        line for line in isolated_lines if "coverage: platform " in line
    )
    assert isolated_heading == standard_heading
    assert isolated_header == standard_header
    assert any(line.startswith("measured.py ") for line in isolated_lines)
    assert sum(line.startswith("TOTAL ") for line in isolated_lines) == 1


def test_iso_report_uses_relative_coverage_data(
    write_plugin_project: WriteTestTree[Path],
) -> None:
    project = write_plugin_project(
        (
            "pyproject.toml",
            """\
[tool.coverage.run]
source = ["measured"]
relative_files = true
[tool.coverage-isolate.test-paths]
"measured.py" = "test_sample.py"
""",
        ),
        ("measured.py", "value = 1"),
        (
            "test_sample.py",
            """\
def test_sample():
    import measured
    assert measured.value == 1
""",
        ),
    )

    result = run_pytest(project, "--iso")

    assert result.returncode == 0, result.stdout + result.stderr
    assert any(
        line.startswith("measured.py ") and line.rstrip().endswith("100%")
        for line in result.stdout.splitlines()
    )
