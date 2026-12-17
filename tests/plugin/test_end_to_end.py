from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.plugin.helpers import run_pytest

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from tests.helpers import WriteTestTree


@pytest.mark.usefixtures("coverage_core")
@pytest.mark.parametrize(
    ("project", "flags", "succeeds"),
    [
        ("passes", [], True),
        ("passes", ["--cov"], True),
        ("passes", ["--cov", "--iso"], False),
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


def test_uncollected_explicit_mapping_fails_isolated_report(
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

    assert result.returncode == 1
    assert "test_missing.py" in result.stdout
    assert "context unavailable" in result.stdout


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
