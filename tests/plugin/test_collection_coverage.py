"""End-to-end checks for collection-time module-scope coverage."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from coverage_isolate.plugin_.state import COLLECTION_CONTEXT
from tests.plugin.helpers import file_contexts, run_pytest, run_report

if TYPE_CHECKING:
    from pathlib import Path

    from tests.helpers import WriteTestTree


@pytest.mark.usefixtures("ctrace_core")
@pytest.mark.parametrize("branch", [True, False])
def test_collection_counts_module_lines_but_not_factory_body(
    write_plugin_project: WriteTestTree[Path],
    branch: bool,
) -> None:
    project = write_plugin_project(
        (
            "pyproject.toml",
            f"""\
[tool.coverage.run]
source = ["subject"]
branch = {str(branch).lower()}
[tool.coverage.report]
show_missing = true
fail_under = 100
[tool.coverage-isolate.test-paths]
"subject.py" = "tests/test_subject.py"
""",
        ),
        (
            "subject.py",
            """\
from pathlib import Path


def make_value():
    value = 7
    return value


VALUE = make_value()


def unused():
    return 0
""",
        ),
        (
            "tests/test_subject.py",
            """\
import subject


def test_value():
    assert subject.VALUE == 7
""",
        ),
    )

    result = run_pytest(project, "--iso")

    assert result.returncode == 1, result.stdout + result.stderr
    source_line = next(
        line for line in result.stdout.splitlines() if line.startswith("subject.py ")
    )
    assert "5-6, 13" in source_line
    assert "context unavailable" not in result.stdout
    contexts = file_contexts(run_report(project), "subject.py")
    assert contexts[1] == {COLLECTION_CONTEXT}
    assert contexts[9] == {COLLECTION_CONTEXT}
    assert contexts[5] == {COLLECTION_CONTEXT}


@pytest.mark.usefixtures("ctrace_core")
def test_import_only_constant_is_fully_covered(
    write_plugin_project: WriteTestTree[Path],
) -> None:
    project = write_plugin_project(
        (
            "pyproject.toml",
            """\
[tool.coverage.run]
source = ["subject"]
[tool.coverage.report]
fail_under = 100
[tool.coverage-isolate.test-paths]
"subject.py" = "test_subject.py"
""",
        ),
        ("subject.py", "VALUE = 7"),
        (
            "test_subject.py",
            """\
from subject import VALUE


def test_value():
    assert VALUE == 7
""",
        ),
    )

    result = run_pytest(project, "--iso")

    assert result.returncode == 0, result.stdout + result.stderr
    assert any(
        line.startswith("subject.py ") and line.rstrip().endswith("100%")
        for line in result.stdout.splitlines()
    )
    assert "context unavailable" not in result.stdout
    assert "could not verify coverage contexts" not in result.stdout


@pytest.mark.usefixtures("ctrace_core")
def test_failed_import_does_not_receive_collection_credit(
    write_plugin_project: WriteTestTree[Path],
) -> None:
    project = write_plugin_project(
        (
            "pyproject.toml",
            """\
[tool.coverage.run]
source = ["subject"]
[tool.coverage-isolate.test-paths]
"subject.py" = "test_subject.py"
""",
        ),
        ("subject.py", 'raise RuntimeError("import failed")'),
        (
            "test_subject.py",
            """\
try:
    import subject
except RuntimeError:
    pass


def test_example():
    assert True
""",
        ),
    )

    result = run_pytest(project, "--iso")

    assert result.returncode == 1, result.stdout + result.stderr
    assert "context unavailable" in result.stdout


@pytest.mark.usefixtures("ctrace_core")
def test_initial_conftest_import_receives_collection_credit(
    write_plugin_project: WriteTestTree[Path],
) -> None:
    project = write_plugin_project(
        (
            "pyproject.toml",
            """\
[tool.coverage.run]
source = ["subject"]
[tool.coverage.report]
fail_under = 100
[tool.coverage-isolate.test-paths]
"subject.py" = "test_subject.py"
""",
        ),
        ("subject.py", "VALUE = 7"),
        ("conftest.py", "import subject"),
        (
            "test_subject.py",
            """\
from subject import VALUE


def test_value():
    assert VALUE == 7
""",
        ),
    )

    result = run_pytest(project, "--iso")

    assert result.returncode == 0, result.stdout + result.stderr
    assert any(
        line.startswith("subject.py ") and line.rstrip().endswith("100%")
        for line in result.stdout.splitlines()
    )
    contexts = file_contexts(run_report(project), "subject.py")
    assert contexts[1] == {COLLECTION_CONTEXT}


@pytest.mark.usefixtures("ctrace_core")
def test_report_context_filter_does_not_change_isolated_table(
    write_plugin_project: WriteTestTree[Path],
) -> None:
    project = write_plugin_project(
        (
            "pyproject.toml",
            """\
[tool.coverage.run]
source = ["subject"]
[tool.coverage.report]
fail_under = 100
contexts = ["does-not-match"]
[tool.coverage-isolate.test-paths]
"subject.py" = "test_subject.py"
""",
        ),
        ("subject.py", "VALUE = 7"),
        (
            "test_subject.py",
            """\
from subject import VALUE


def test_value():
    assert VALUE == 7
""",
        ),
    )

    result = run_pytest(project, "--iso")

    assert result.returncode == 0, result.stdout + result.stderr
    assert any(
        line.startswith("subject.py ") and line.rstrip().endswith("100%")
        for line in result.stdout.splitlines()
    )


@pytest.mark.usefixtures("ctrace_core")
def test_collection_credits_class_declarations_but_not_factory_body(
    write_plugin_project: WriteTestTree[Path],
) -> None:
    project = write_plugin_project(
        (
            "pyproject.toml",
            """\
[tool.coverage.run]
source = ["subject"]
[tool.coverage.report]
show_missing = true
fail_under = 100
[tool.coverage-isolate.test-paths]
"subject.py" = "test_subject.py"
""",
        ),
        (
            "subject.py",
            """\
from enum import Enum


def factory():
    return 7


class Mode(Enum):
    ONE = 1


class Item:
    VALUE = factory()

    def value(self):
        return self.VALUE
""",
        ),
        (
            "test_subject.py",
            """\
from subject import Item, Mode


def test_value():
    assert Item().value() == 7
    assert Mode.ONE.value == 1
""",
        ),
    )

    result = run_pytest(project, "--iso")

    assert result.returncode == 1, result.stdout + result.stderr
    row = next(
        line for line in result.stdout.splitlines() if line.startswith("subject.py ")
    )
    assert row.rstrip().endswith("5")
    assert "context unavailable" not in result.stdout
