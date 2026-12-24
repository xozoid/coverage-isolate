from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from coverage import CoverageData

from tests.plugin.helpers import run_pytest

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from tests.helpers import WriteTestTree


@pytest.fixture
def split_project(write_plugin_project: WriteTestTree[Path]) -> Path:
    """Create a project with two test files covering different branches.

    Returns:
        The project root.
    """
    return write_plugin_project(
        (
            "pyproject.toml",
            """\
[tool.coverage.run]
source = ["src"]
branch = true
[tool.coverage.report]
fail_under = 100
show_missing = true
[tool.coverage-isolate.test-paths]
"src/encoding.py" = ["tests/test_blocklist.py", "tests/test_encoding.py"]
"src/api.py" = "tests/test_api.py"
""",
        ),
        (
            "src/encoding.py",
            """\
def encode(value):
    if value:
        return "encoded"
    return "empty"
""",
        ),
        ("src/api.py", "def value():\n    return 42\n"),
        (
            "tests/test_blocklist.py",
            """\
from src.encoding import encode

def test_empty():
    assert encode('') == 'empty'
""",
        ),
        (
            "tests/test_encoding.py",
            """\
from src.encoding import encode

def test_full():
    assert encode('x') == 'encoded'
""",
        ),
        (
            "tests/test_api.py",
            """\
from src.api import value

def test_value():
    assert value() == 42
""",
        ),
    )


@pytest.mark.parametrize("test_file", ["test_blocklist.py", "test_encoding.py"])
def test_split_file_matches_standard_coverage(
    split_project: Path,
    test_file: str,
) -> None:
    target = f"tests/{test_file}"
    standard = run_pytest(split_project, "--cov", "--cov-fail-under=0", target)

    isolated = run_pytest(split_project, "--iso", "--cov-fail-under=0", target)

    assert standard.returncode == 0, standard.stdout + standard.stderr
    assert isolated.returncode == 0, isolated.stdout + isolated.stderr
    standard_row = next(
        line
        for line in standard.stdout.splitlines()
        if line.startswith("src/encoding.py")
    )
    isolated_row = next(
        line
        for line in isolated.stdout.splitlines()
        if line.startswith("src/encoding.py")
    )
    assert standard_row.split() == isolated_row.split()
    assert "src/api.py" not in isolated.stdout


def test_split_test_file_reports_threshold_failure(split_project: Path) -> None:
    result = run_pytest(split_project, "--iso", "tests/test_blocklist.py")

    assert result.returncode == 1
    assert "1 passed" in result.stdout
    assert "is below the 100% threshold" in result.stdout


@pytest.mark.parametrize("target", ["src", "src/api.py", "tests/test_api.py"])
def test_full_source_and_test_selections_keep_threshold(
    split_project: Path,
    target: str,
) -> None:
    result = run_pytest(split_project, "--iso", target)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Per-file threshold: 100%" in result.stdout
    assert "src/api.py" in result.stdout


def test_missing_test_path_has_pytest_diagnostic(split_project: Path) -> None:
    result = run_pytest(split_project, "--iso", "tests/test_missing.py")

    assert result.returncode != 0
    assert "file or directory not found" in result.stderr
    assert "tests/test_missing.py" in result.stderr


def test_mixed_source_and_test_selection_reports_both_sources(
    split_project: Path,
) -> None:
    result = run_pytest(
        split_project,
        "--iso",
        "src/api.py",
        "tests/test_blocklist.py",
    )

    assert result.returncode == 1
    assert "src/api.py" in result.stdout
    assert "src/encoding.py" in result.stdout
    assert "is below the 100% threshold" in result.stdout


def test_module_style_coverage_source_selects_its_test(
    write_plugin_project: WriteTestTree[Path],
) -> None:
    project = write_plugin_project(
        (
            "pyproject.toml",
            """\
[tool.coverage.run]
source = ["pkg.module"]
[tool.pytest.ini_options]
pythonpath = ["."]
""",
        ),
        ("pkg/__init__.py", ""),
        ("pkg/module.py", "def value():\n    return 42\n"),
        (
            "tests/test_module.py",
            """\
from pkg.module import value
def test_value():
    assert value() == 42
""",
        ),
    )

    result = run_pytest(project, "--iso", "pkg/module.py")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "1 passed" in result.stdout
    assert "pkg/module.py" in result.stdout


def test_test_selection_ignores_unrelated_unmapped_source(
    write_plugin_project: WriteTestTree[Path],
) -> None:
    project = write_plugin_project(
        ("pyproject.toml", "[tool.coverage.run]\nsource = ['src']\n"),
        ("src/mapped.py", "VALUE = 1\n"),
        ("src/unmapped.py", "VALUE = 2\n"),
        (
            "tests/test_mapped.py",
            """\
from src import mapped
def test_mapped():
    assert mapped.VALUE == 1
""",
        ),
    )

    result = run_pytest(project, "--iso", "tests/test_mapped.py")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "src/mapped.py" in result.stdout
    assert "src/unmapped.py" not in result.stdout


def test_test_selection_without_a_mapping_fails_clearly(
    write_plugin_project: WriteTestTree[Path],
) -> None:
    project = write_plugin_project(
        ("pyproject.toml", "[tool.coverage.run]\nsource = ['src']\n"),
        ("src/unmapped.py", "VALUE = 2\n"),
        ("tests/test_other.py", "def test_other(): pass\n"),
    )

    result = run_pytest(project, "--iso", "tests/test_other.py")

    assert result.returncode != 0
    assert "no source mappings for the selected tests" in result.stderr


@pytest.mark.parametrize("project", ["passes"])
@pytest.mark.parametrize("source", ["mock/add.py", "mock/add.py mock/add.py"])
def test_iso_source_targets_run_mapped_tests(
    source: str,
    copied_project: Path,
    project: str,
) -> None:
    result = run_pytest(copied_project, "--iso", *source.split())

    assert result.returncode == 0, result.stdout + result.stderr
    assert "mock/add.py" in result.stdout
    assert "1 passed" in result.stdout
    assert "mock/subtract.py" not in result.stdout


@pytest.mark.parametrize("project", ["passes"])
def test_iso_source_directory_runs_mapped_tests(copied_project: Path) -> None:
    result = run_pytest(copied_project, "--iso", "mock")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "mock/add.py" in result.stdout
    assert "mock/subtract.py" in result.stdout
    assert "2 passed" in result.stdout


@pytest.mark.parametrize("project", ["passes"])
def test_iso_test_target_reports_only_its_mapped_source(copied_project: Path) -> None:
    result = run_pytest(copied_project, "--iso", "tests/test_add.py")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "1 passed" in result.stdout
    assert "mock/add.py" in result.stdout
    assert "mock/subtract.py" not in result.stdout


def test_iso_preserves_existing_coverage_data(sample_plugin_project: Path) -> None:
    existing = sample_plugin_project / ".coverage"
    existing.write_bytes(b"existing coverage data")

    result = run_pytest(sample_plugin_project, "--iso")

    assert result.returncode == 0, result.stdout + result.stderr
    assert existing.read_bytes() == b"existing coverage data"
    assert (sample_plugin_project / ".coverage-isolate").is_file()


def test_iso_respects_explicit_coverage_file(sample_plugin_project: Path) -> None:
    data_file = sample_plugin_project / "custom-coverage"

    result = run_pytest(sample_plugin_project, "--iso", coverage_file=data_file)

    assert result.returncode == 0, result.stdout + result.stderr
    assert data_file.is_file()
    assert not (sample_plugin_project / ".coverage-isolate").exists()


def test_iso_shared_test_target_runs_once_in_one_session(
    write_plugin_project: WriteTestTree[Path],
) -> None:
    project = write_plugin_project(
        (
            "pyproject.toml",
            """\
[tool.coverage.run]
source = ["src"]
[tool.coverage-isolate.test-paths]
"src/first.py" = "tests"
"src/second.py" = "tests/test_shared.py"
""",
        ),
        ("src/first.py", "VALUE = 1\n"),
        ("src/second.py", "VALUE = 2\n"),
        (
            "tests/test_shared.py",
            """\
import pytest
from src import first, second

@pytest.fixture(scope="session", autouse=True)
def session_marker():
    with open("sessions", "a") as marker:
        marker.write("started\\n")

def test_both():
    assert first.VALUE + second.VALUE == 3
""",
        ),
    )

    result = run_pytest(project, "--iso", "src/first.py", "src/second.py")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "1 passed" in result.stdout
    assert "src/first.py" in result.stdout
    assert "src/second.py" in result.stdout
    assert (project / "sessions").read_text() == "started\n"


@pytest.mark.parametrize("project", ["passes"])
def test_iso_replaces_contexts_from_previous_run(copied_project: Path) -> None:
    first = run_pytest(copied_project, "--iso", "mock/add.py")
    assert first.returncode == 0, first.stdout + first.stderr

    second = run_pytest(copied_project, "--iso", "mock/subtract.py")

    assert second.returncode == 0, second.stdout + second.stderr
    data = CoverageData(basename=str(copied_project / ".coverage-isolate"))
    data.read()
    assert "tests/test_subtract.py" in data.measured_contexts()
    assert "tests/test_add.py" not in data.measured_contexts()


@pytest.mark.usefixtures("coverage_core")
@pytest.mark.parametrize(
    ("project", "flags", "succeeds"),
    [
        ("passes", [], True),
        ("passes", ["--cov"], True),
        ("passes", ["--cov", "--iso"], True),
        ("passes", ["--cov", "--iso", "--cov-fail-under=0"], True),
        ("fails-iso", [], True),
        ("fails-iso", ["--cov"], True),
        ("fails-iso", ["--cov", "--iso"], False),
        ("fails-cov", [], True),
        ("fails-cov", ["--cov"], False),
        ("fails-cov", ["--cov", "--iso"], False),
    ],
)
def test_projects_end_to_end(
    project: str,
    flags: Iterable[str],
    succeeds: bool,
    copied_project: Path,
) -> None:
    result = run_pytest(copied_project, *flags)

    if "cannot use coverage.py's sysmon core" in result.stderr:
        pytest.skip("sysmon is rejected for isolated coverage")
    if result.returncode not in {0, 1}:
        pytest.fail(
            f"pytest exited with {result.returncode}:\n{result.stdout}{result.stderr}",
        )
    assert result.returncode == (0 if succeeds else 1), result.stdout + result.stderr


def test_explicit_test_selection_ignores_unselected_mapping(
    write_plugin_project: WriteTestTree[Path],
) -> None:
    project = write_plugin_project(
        (
            "pyproject.toml",
            """\
[tool.coverage.run]
source = ["subject"]
[tool.coverage-isolate.test-paths]
"subject.py" = ["test_present.py", "test_missing.py"]
""",
        ),
        ("subject.py", "VALUE = 1"),
        (
            "test_present.py",
            """\
def test_present():
    import subject
    assert subject.VALUE == 1
""",
        ),
        ("test_missing.py", "def test_missing(): pass"),
    )

    result = run_pytest(project, "--iso", "test_present.py")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "subject.py" in result.stdout
    assert "context unavailable" not in result.stdout


@pytest.mark.parametrize("section", ["run", "report"])
def test_coverage_omit_excludes_unmapped_source_from_isolated_report(
    write_plugin_project: WriteTestTree[Path],
    section: str,
) -> None:
    project = write_plugin_project(
        (
            "pyproject.toml",
            f"""\
[tool.coverage.run]
source = ["src"]
[tool.coverage.{section}]
omit = ["*/generated.py"]
[tool.coverage-isolate.test-paths]
"src/kept.py" = "tests/test_kept.py"
"""
            if section == "report"
            else """\
[tool.coverage.run]
source = ["src"]
omit = ["*/generated.py"]
[tool.coverage-isolate.test-paths]
"src/kept.py" = "tests/test_kept.py"
""",
        ),
        ("src/kept.py", "VALUE = 1"),
        ("src/generated.py", "VALUE = 2"),
        (
            "tests/test_kept.py",
            """\
def test_kept():
    from src import kept
    assert kept.VALUE == 1
""",
        ),
    )

    result = run_pytest(project, "--iso")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "src/kept.py" in result.stdout
    assert "src/generated.py" not in result.stdout


def test_reports_every_source_without_a_test_target(
    write_plugin_project: WriteTestTree[Path],
) -> None:
    project = write_plugin_project(
        (
            "pyproject.toml",
            """\
[tool.coverage.run]
source = ["src"]
""",
        ),
        ("src/first.py", "VALUE = 1"),
        ("src/last.py", "VALUE = 2"),
        ("tests/test_sample.py", "def test_sample(): pass"),
    )

    result = run_pytest(project, "--iso")

    assert result.returncode != 0
    assert "No test target found for source" in result.stderr
    assert "src/first.py" in result.stderr
    assert "src/last.py" in result.stderr
    assert "tests/test_first.py" in result.stderr
    assert "tests/test_last.py" in result.stderr


@pytest.mark.parametrize("absolute", [False, True])
def test_multiple_source_roots_and_fixture_lifecycles(
    write_plugin_project: WriteTestTree[Path],
    absolute: bool,
) -> None:
    project = write_plugin_project(
        (
            "pyproject.toml",
            """\
[tool.coverage.run]
source = ["first", "second"]
branch = true
[tool.coverage-isolate.test-paths]
"first/alpha.py" = "tests/test_both.py"
"second/beta.py" = "tests/test_both.py"
""",
        ),
        (
            "first/alpha.py",
            """\
def value():
    return 1
""",
        ),
        (
            "second/beta.py",
            """\
def value():
    return 2
""",
        ),
        (
            "tests/test_both.py",
            """\
import pytest
from first import alpha
from second import beta

@pytest.fixture(scope="session", autouse=True)
def session_marker():
    with open("sessions", "a") as marker:
        marker.write("session\\n")

@pytest.fixture(scope="module")
def values():
    with open("modules", "a") as marker:
        marker.write("module\\n")
    return alpha.value(), beta.value()

@pytest.mark.parametrize("index, expected", [(0, 1), (1, 2)])
def test_values(values, index, expected):
    assert values[index] == expected
""",
        ),
    )
    target = str(project / "tests/test_both.py") if absolute else "tests/test_both.py"
    result = run_pytest(project, "--iso", target)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "2 passed" in result.stdout
    assert "first/alpha.py" in result.stdout
    assert "second/beta.py" in result.stdout
    assert (project / "sessions").read_text() == "session\n"
    assert (project / "modules").read_text() == "module\n"
