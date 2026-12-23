from __future__ import annotations

from typing import TYPE_CHECKING

import coverage
import pytest

from coverage_isolate.plugin_.state import COLLECTION_CONTEXT
from coverage_isolate.reporting import analyze_coverage
from coverage_isolate.reporting.models import CollectionInfo
from coverage_isolate.reporting.terminal import format_terminal_report

if TYPE_CHECKING:
    from pathlib import Path

    from tests.helpers import TreePaths, WriteTestTree


@pytest.mark.parametrize("branch", [False, True])
@pytest.mark.parametrize("static", [False, True])
def test_collection_only_credits_executed_module_scope_lines(
    write_test_tree: WriteTestTree[TreePaths],
    tmp_path: Path,
    branch: bool,
    static: bool,
) -> None:
    root, (source,), _ = write_test_tree(
        (
            "subject.py",
            """\
def factory():
    return 5
VALUE = factory()
def use():
    return VALUE
""",
        ),
    )
    cov = coverage.Coverage(data_file=tmp_path / ".coverage", config_file=False)
    if static:
        cov.set_option("run:context", "build")
    data = cov.get_data()
    prefix = "build|" if static else ""
    data.set_context(prefix + COLLECTION_CONTEXT)
    if branch:
        data.add_arcs({str(source): [(-1, 1), (1, 3), (3, 2), (2, 3), (3, 4)]})
        data.set_context(prefix + "tests/test_subject.py")
        data.add_arcs({str(source): [(-4, 5), (5, -4)]})
    else:
        data.add_lines({str(source): [1, 2, 3, 4]})
        data.set_context(prefix + "tests/test_subject.py")
        data.add_lines({str(source): [5]})
    collection = CollectionInfo(
        frozenset({source}),
        frozenset({"tests/test_subject.py"}),
    )

    report = analyze_coverage(
        cov,
        {source: (root / "tests/test_subject.py",)},
        root,
        threshold=100,
        collection=collection,
    )

    assert report.rows[0].lines_covered == 4
    assert report.rows[0].lines_total == 5
    assert report.rows[0].missing == "2"
    assert not report.passed
    assert "80%" in format_terminal_report(cov, report, config_file=False)


def test_collection_credits_class_scope_but_not_function_bodies(
    write_test_tree: WriteTestTree[TreePaths],
    tmp_path: Path,
) -> None:
    root, (source,), _ = write_test_tree(
        (
            "subject.py",
            """\
class Example:
    VALUE = 1
async def factory():
    return 2
VALUE = 3
""",
        ),
    )
    cov = coverage.Coverage(data_file=tmp_path / ".coverage", config_file=False)
    data = cov.get_data()
    data.set_context(COLLECTION_CONTEXT)
    data.add_lines({str(source): [1, 2, 3, 4, 5]})
    collection = CollectionInfo(frozenset({source}), frozenset({"test_subject.py"}))

    report = analyze_coverage(
        cov,
        {source: (root / "test_subject.py",)},
        root,
        collection=collection,
    )

    assert report.rows[0].missing == "4"
    assert not report.rows[0].unavailable_contexts
    assert "80%" in format_terminal_report(cov, report, config_file=False)


def test_collection_does_not_credit_branch_outcomes(
    write_test_tree: WriteTestTree[TreePaths],
    tmp_path: Path,
) -> None:
    root, (source,), _ = write_test_tree(
        (
            "subject.py",
            """\
FLAG = True
if FLAG:
    VALUE = 1
else:
    VALUE = 2
""",
        ),
    )
    cov = coverage.Coverage(data_file=tmp_path / ".coverage", config_file=False)
    data = cov.get_data()
    data.set_context(COLLECTION_CONTEXT)
    data.add_arcs({str(source): [(-1, 1), (1, 2), (2, 3), (3, -1)]})
    collection = CollectionInfo(frozenset({source}), frozenset({"test_subject.py"}))

    report = analyze_coverage(
        cov,
        {source: (root / "test_subject.py",)},
        root,
        collection=collection,
    )

    assert report.rows[0].lines_covered == 3
    assert report.rows[0].branches_covered == 0
    assert report.rows[0].branches_total == 2
