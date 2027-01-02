from __future__ import annotations

import runpy
from dataclasses import replace
from typing import TYPE_CHECKING

import coverage
import pytest

from coverage_isolate.reporting import analyze_coverage
from coverage_isolate.reporting.terminal import format_terminal_report

if TYPE_CHECKING:
    from pathlib import Path
    from typing import IO

    from tests.helpers import TreePaths, WriteTestTree


@pytest.mark.parametrize("branch", [False, True])
@pytest.mark.parametrize("static_context", [None, "build"])
def test_terminal_report_uses_selected_contexts(
    write_test_tree: WriteTestTree[TreePaths],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    branch: bool,
    static_context: str | None,
) -> None:
    monkeypatch.setenv("COVERAGE_CORE", "ctrace")
    root, (source,), _ = write_test_tree(
        (
            "subject.py",
            """\
value = 1
if value:
    result = 2
""",
        ),
    )
    data_file = tmp_path / ".coverage"
    cov = coverage.Coverage(data_file=data_file, config_file=False, branch=branch)
    if static_context:
        cov.set_option("run:context", static_context)
    cov.start()
    cov.switch_context("tests/selected.py")
    runpy.run_path(str(source))
    cov.stop()
    cov.save()
    report = analyze_coverage(
        cov,
        {source: (root / "tests/selected.py",)},
        root,
        threshold=100,
    )

    calls: list[list[str]] = []
    original_report = coverage.Coverage.report

    def record_report(
        instance: coverage.Coverage,
        *,
        morfs: list[str],
        file: IO[str],
    ) -> float:
        calls.append(morfs)
        return original_report(instance, morfs=morfs, file=file)

    monkeypatch.setattr(coverage.Coverage, "report", record_report)
    output = format_terminal_report(cov, report, config_file=False)

    assert calls == [[str(source)]]
    assert "Name " in output
    assert "TOTAL " in output
    assert "100%" in output
    assert "Per-file threshold: 100%" in output


def test_terminal_report_marks_unavailable_contexts(
    write_test_tree: WriteTestTree[TreePaths],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("COVERAGE_CORE", "ctrace")
    root, (source,), _ = write_test_tree(("subject.py", "value = 1"))
    cov = coverage.Coverage(data_file=tmp_path / ".coverage", config_file=False)
    cov.start()
    cov.switch_context("tests/other.py")
    runpy.run_path(str(source))
    cov.stop()
    cov.save()
    report = replace(analyze_coverage(cov, {source: ()}, root), threshold=None)

    output = format_terminal_report(cov, report, config_file=False)

    assert "Per-file threshold" not in output
    assert "context unavailable: <no mapped test files>" in output
    assert "0%" in output


def test_terminal_report_explains_threshold_failure(
    write_test_tree: WriteTestTree[TreePaths],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("COVERAGE_CORE", "ctrace")
    root, (source,), _ = write_test_tree(
        ("subject.py", "value = 1\nif value:\n    result = 2\nelse:\n    result = 3\n"),
    )
    cov = coverage.Coverage(data_file=tmp_path / ".coverage", config_file=False)
    cov.start()
    cov.switch_context("tests/test_subject.py")
    runpy.run_path(str(source))
    cov.stop()
    cov.save()
    report = analyze_coverage(
        cov,
        {source: (root / "tests/test_subject.py",)},
        root,
        threshold=100,
    )

    output = format_terminal_report(cov, report, config_file=False)

    assert f"FAIL: {source}: coverage" in output
    assert "is below the 100% threshold" in output


def test_terminal_report_filters_each_source_to_its_own_contexts(
    write_test_tree: WriteTestTree[TreePaths],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("COVERAGE_CORE", "ctrace")
    root, (first, second), _ = write_test_tree(
        ("first.py", "first = 1"),
        ("second.py", "second = 2"),
    )
    cov = coverage.Coverage(data_file=tmp_path / ".coverage", config_file=False)
    cov.start()
    cov.switch_context("tests/first.py")
    runpy.run_path(str(first))
    runpy.run_path(str(second))
    cov.switch_context("tests/second.py")
    runpy.run_path(str(second))
    cov.stop()
    cov.save()
    report = analyze_coverage(
        cov,
        {
            first: (root / "tests/second.py",),
            second: (root / "tests/second.py",),
        },
        root,
    )

    output = format_terminal_report(cov, report, config_file=False)

    first_line = next(line for line in output.splitlines() if "first.py" in line)
    second_line = next(line for line in output.splitlines() if "second.py" in line)
    assert first_line.endswith("0%")
    assert second_line.endswith("100%")
