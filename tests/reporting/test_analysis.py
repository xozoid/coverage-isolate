from __future__ import annotations

import runpy
from typing import TYPE_CHECKING, cast

import coverage
import pytest

from coverage_isolate import reporting
from coverage_isolate.exceptions import CoverageReportError
from coverage_isolate.reporting import analysis

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.helpers import TreePaths, WriteTestTree


@pytest.fixture(autouse=True)
def use_ctrace_core(monkeypatch: pytest.MonkeyPatch) -> None:
    """Use reliable context switching for coverage datasets in these tests."""
    monkeypatch.setenv("COVERAGE_CORE", "ctrace")


def _record(
    data_file: Path,
    source: Path,
    context: str,
    *,
    choose_value: bool = True,
) -> None:
    """Execute source under one named test-file context."""
    cov = coverage.Coverage(data_file=data_file, config_file=False, branch=True)
    cov.load()
    cov.start()
    cov.switch_context(context)
    namespace = runpy.run_path(str(source))
    choose = cast("Callable[[bool], int]", namespace["choose"])
    choose(choose_value)
    cov.stop()
    cov.save()


def test_uses_only_exact_mapped_contexts_and_unions_multiple_files(
    tmp_path: Path,
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    root, (source,), _ = write_test_tree(
        (
            "subject.py",
            """\
def choose(value):
    if value:
        return 1
    return 0
""",
        ),
    )
    data_file = tmp_path / ".coverage"
    first = root / "tests/test_[first].py"
    second = root / "tests/test_second.py"
    _record(
        data_file,
        source,
        first.relative_to(root).as_posix(),
        choose_value=False,
    )
    _record(
        data_file,
        source,
        second.relative_to(root).as_posix(),
        choose_value=True,
    )
    _record(data_file, source, "tests/test_[first].py-extra")
    _record(data_file, source, "tests/test_unrelated.py")
    cov = coverage.Coverage(data_file=data_file, config_file=False, branch=True)
    cov.load()

    report = reporting.analyze_coverage(
        cov,
        {source: (first, second)},
        root,
    )

    row = report.rows[0]
    assert row.contexts == ("tests/test_[first].py", "tests/test_second.py")
    assert row.lines_covered == row.lines_total
    assert row.branches_covered == row.branches_total
    assert row.unavailable_contexts == ()
    assert report.passed


def test_context_mismatch_marks_row_failed_and_formats_diagnostic(
    tmp_path: Path,
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    root, (source,), _ = write_test_tree(("subject.py", "value = 1"))
    cov = coverage.Coverage(data_file=tmp_path / ".coverage", config_file=False)
    cov.start()
    cov.switch_context("tests/other.py")
    runpy.run_path(str(source))
    cov.stop()
    cov.save()
    loaded = coverage.Coverage(data_file=tmp_path / ".coverage", config_file=False)
    loaded.load()

    report = reporting.analyze_coverage(
        loaded,
        {source: (root / "tests/test_expected.py",)},
        root,
        threshold=100,
    )

    assert not report.passed
    assert report.rows[0].unavailable_contexts == ("tests/test_expected.py",)
    assert "context unavailable" in report.format()


def test_registered_context_without_lines_is_unavailable(
    tmp_path: Path,
    write_test_tree: WriteTestTree[TreePaths],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, (source,), _ = write_test_tree(("subject.py", "value = 1"))
    cov = coverage.Coverage(data_file=tmp_path / ".coverage", config_file=False)
    cov.start()
    cov.switch_context("tests/other.py")
    runpy.run_path(str(source))
    cov.stop()
    data = cov.get_data()
    monkeypatch.setattr(data, "measured_contexts", lambda: {"tests/test_expected.py"})

    report = reporting.analyze_coverage(
        cov,
        {source: (root / "tests/test_expected.py",)},
        root,
    )

    assert not report.passed
    assert report.rows[0].unavailable_contexts == ("tests/test_expected.py",)


def test_per_file_threshold_uses_combined_line_and_branch_percentage(
    tmp_path: Path,
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    root, (source,), _ = write_test_tree(
        (
            "subject.py",
            """\
def choose(value):
    if value:
        return 1
    return 0
""",
        ),
    )
    data_file = tmp_path / ".coverage"
    test_file = root / "tests/test_choose.py"
    _record(data_file, source, "tests/test_choose.py")
    cov = coverage.Coverage(data_file=data_file, config_file=False, branch=True)
    cov.load()

    report = reporting.analyze_coverage(
        cov,
        {source: (test_file,)},
        root,
        threshold=100,
    )

    assert not report.passed
    assert report.rows[0].branches_total > 0
    assert report.rows[0].percent < 100
    assert "->" in report.rows[0].missing
    assert report.rows[0].branches_partial == 1
    assert "  1  " in report.format()


def test_line_only_data_omits_branch_metrics(
    tmp_path: Path,
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    root, (source,), _ = write_test_tree(
        (
            "subject.py",
            """\
first = 1
second = 2
third = 3
""",
        ),
    )
    data_file = tmp_path / ".coverage"
    test_file = root / "tests/test_subject.py"
    cov = coverage.Coverage(data_file=data_file, config_file=False, branch=False)
    cov.start()
    cov.switch_context("tests/test_subject.py")
    runpy.run_path(str(source))
    cov.stop()
    cov.save()
    loaded = coverage.Coverage(data_file=data_file, config_file=False, branch=False)
    loaded.load()

    report = reporting.analyze_coverage(loaded, {source: (test_file,)}, root)

    row = report.rows[0]
    assert row.branches_total == 0
    assert row.branches_partial == 0
    assert not row.missing


def test_missing_lines_are_compressed_and_branch_start_lines_omitted(
    tmp_path: Path,
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    root, (source,), _ = write_test_tree(
        (
            "subject.py",
            """\
def choose(value):
    if value:
        return 1
    if not value:
        first = 2
        second = 3
        return first + second
""",
        ),
    )
    data_file = tmp_path / ".coverage"
    test_file = root / "tests/test_subject.py"
    _record(data_file, source, "tests/test_subject.py")
    loaded = coverage.Coverage(data_file=data_file, config_file=False, branch=True)
    loaded.load()

    report = reporting.analyze_coverage(loaded, {source: (test_file,)}, root)

    assert "4-7" in report.rows[0].missing
    assert "2->" in report.rows[0].missing
    assert "4->" not in report.rows[0].missing


def test_unrelated_context_does_not_cover_selected_source_branches(
    tmp_path: Path,
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    root, (source,), _ = write_test_tree(
        (
            "subject.py",
            """\
def choose(value):
    if value:
        return 1
    return 0
""",
        ),
    )
    data_file = tmp_path / ".coverage"
    mapped = root / "tests/test_mapped.py"
    _record(data_file, source, "tests/test_mapped.py", choose_value=True)
    _record(data_file, source, "tests/test_unrelated.py", choose_value=False)
    loaded = coverage.Coverage(data_file=data_file, config_file=False, branch=True)
    loaded.load()

    report = reporting.analyze_coverage(loaded, {source: (mapped,)}, root)

    assert report.rows[0].branches_covered < report.rows[0].branches_total
    assert report.rows[0].percent < 100


def test_json_report_error_is_wrapped_as_coverage_report_error(
    tmp_path: Path,
    write_test_tree: WriteTestTree[TreePaths],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, (source,), _ = write_test_tree(("subject.py", "value = 1"))
    data_file = tmp_path / ".coverage"
    test_file = root / "tests/test_subject.py"
    cov = coverage.Coverage(data_file=data_file, config_file=False)
    cov.start()
    cov.switch_context("tests/test_subject.py")
    runpy.run_path(str(source))
    cov.stop()
    cov.save()
    loaded = coverage.Coverage(data_file=data_file, config_file=False)
    loaded.load()

    def fail_report(*args: object, **kwargs: object) -> None:
        message = "report failed"
        raise OSError(message)

    monkeypatch.setattr(loaded, "json_report", fail_report)
    with pytest.raises(
        CoverageReportError,
        match="Could not analyze isolated coverage",
    ):
        reporting.analyze_coverage(loaded, {source: (test_file,)}, root)


def test_coverage_data_error_is_wrapped(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cov = coverage.Coverage(config_file=False)

    def fail_data() -> None:
        message = "data unavailable"
        raise coverage.CoverageException(message)

    monkeypatch.setattr(cov, "get_data", fail_data)
    with pytest.raises(
        CoverageReportError,
        match="Could not analyze isolated coverage",
    ):
        reporting.analyze_coverage(cov, {}, tmp_path)


def test_existing_report_error_is_propagated(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "subject.py"
    error = CoverageReportError("source report missing")
    cov = coverage.Coverage(config_file=False)

    def fail_analysis(*args: object, **kwargs: object) -> None:
        raise error

    monkeypatch.setattr(analysis, "_analyze_source", fail_analysis)
    with pytest.raises(CoverageReportError) as raised:
        reporting.analyze_coverage(cov, {source: ()}, tmp_path)

    assert raised.value is error


def test_empty_mapping_marks_source_unavailable(tmp_path: Path) -> None:
    source = tmp_path / "subject.py"
    cov = coverage.Coverage(config_file=False)

    report = reporting.analyze_coverage(cov, {source: ()}, tmp_path)

    assert report.rows[0].unavailable_contexts == ("<no mapped test files>",)


def test_context_outside_project_uses_absolute_path(tmp_path: Path) -> None:
    source = tmp_path / "subject.py"
    outside_test = tmp_path.parent / "outside_test.py"
    cov = coverage.Coverage(config_file=False)

    report = reporting.analyze_coverage(cov, {source: (outside_test,)}, tmp_path)

    assert report.rows[0].contexts == (outside_test.resolve().as_posix(),)


def test_report_omitting_source_raises_coverage_report_error(
    tmp_path: Path,
    write_test_tree: WriteTestTree[TreePaths],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, (source,), _ = write_test_tree(
        (
            "subject.py",
            """\
def choose(value):
    return value
""",
        ),
    )
    test_file = tmp_path / "tests/test_subject.py"
    data_file = tmp_path / ".coverage"
    _record(data_file, source, "tests/test_subject.py")
    cov = coverage.Coverage(data_file=data_file, config_file=False, branch=True)
    cov.load()

    def other_reports(*args: object, **kwargs: object) -> dict[str, dict[str, object]]:
        return {"other.py": {}}

    monkeypatch.setattr(analysis, "_source_reports", other_reports)
    with pytest.raises(CoverageReportError, match="omitted source file"):
        reporting.analyze_coverage(cov, {source: (test_file,)}, tmp_path)


def test_missing_lines_compress_only_consecutive_line_numbers(
    tmp_path: Path,
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    root, (source,), _ = write_test_tree(
        (
            "subject.py",
            """\
def choose(value):
    if value:
        missing_one = 1
    covered_one = 2
    if value:
        missing_two = 3
    covered_two = 4
""",
        ),
    )
    data_file = tmp_path / ".coverage"
    test_file = root / "tests/test_subject.py"
    _record(data_file, source, "tests/test_subject.py", choose_value=False)
    cov = coverage.Coverage(data_file=data_file, config_file=False, branch=True)
    cov.load()

    report = reporting.analyze_coverage(cov, {source: (test_file,)}, root)

    assert "3, 6" in report.rows[0].missing
