"""Analyze coverage data using exact test-file contexts."""

from __future__ import annotations

import contextlib
import json
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, cast

import coverage
from coverage.results import should_fail_under

import coverage_isolate.exceptions as exc
from coverage_isolate.reporting.collection import copy_source_data, selected_coverage
from coverage_isolate.reporting.models import (
    CollectionInfo,
    CoverageReport,
    CoverageRow,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence


@dataclass(frozen=True)
class _AnalysisOptions:
    """Shared analysis settings for each source row."""

    cov: coverage.Coverage
    project_root: Path
    measured: set[str]
    static_context: str | None
    threshold: float | None
    precision: int
    collection_sources: frozenset[Path]
    executed_contexts: frozenset[str]


def analyze_coverage(
    cov: coverage.Coverage,
    source_tests: Mapping[Path, Sequence[Path]],
    project_root: Path,
    *,
    threshold: float | None = None,
    collection: CollectionInfo | None = None,
) -> CoverageReport:
    """Analyze source files using only their mapped test-file contexts.

    Args:
        cov: The active coverage.py instance, retaining its configuration.
        source_tests: Source paths mapped to one or more test files.
        project_root: Root used to name test-file contexts.
        threshold: Optional minimum percentage required for every source row.
        collection: Successfully imported sources and executed test files.

    Returns:
        Per-source line and branch statistics and the aggregate threshold result.

    Raises:
        CoverageReportError: If coverage data is unreadable or a source cannot
            be analyzed.
    """
    try:
        data = cov.get_data()
        configured_threshold = cov.get_option("report:fail_under")
    except coverage.CoverageException as error:
        msg = f"Could not analyze isolated coverage: {error}"
        raise exc.CoverageReportError(msg) from error
    effective_threshold = threshold if threshold is not None else configured_threshold
    configured_context = cov.get_option("run:context")
    configured_precision = cov.get_option("report:precision")
    options = _AnalysisOptions(
        cov=cov,
        project_root=project_root,
        measured={
            context
            for filename in data.measured_files()
            for line_contexts in data.contexts_by_lineno(filename).values()
            for context in line_contexts
        },
        static_context=(
            configured_context if isinstance(configured_context, str) else None
        ),
        threshold=cast("float | None", effective_threshold),
        collection_sources=collection.sources if collection else frozenset[Path](),
        executed_contexts=collection.executed_contexts
        if collection
        else frozenset[str](),
        precision=(
            configured_precision if isinstance(configured_precision, int) else 0
        ),
    )
    rows_list: list[CoverageRow] = []
    for source, test_files in sorted(source_tests.items()):
        try:
            rows_list.append(_analyze_source(source, test_files, options))
        except exc.CoverageReportError:
            raise
        except Exception as error:
            msg = f"Could not analyze isolated coverage for {source}: {error}"
            raise exc.CoverageReportError(msg) from error
    rows = tuple(rows_list)
    return CoverageReport(
        rows,
        all(row.passed for row in rows),
        options.threshold,
        options.precision,
        options.collection_sources,
    )


def _analyze_source(
    source: Path,
    test_files: Sequence[Path],
    options: _AnalysisOptions,
) -> CoverageRow:
    """Build one source row from selected test-file contexts.

    Returns:
        The coverage row for the source file.
    """
    contexts = tuple(
        sorted(_context_path(path, options.project_root) for path in test_files),
    )
    full_contexts = tuple(
        f"{options.static_context}|{context}" if options.static_context else context
        for context in contexts
    )
    unavailable = tuple(
        full
        for context, full in zip(contexts, full_contexts, strict=True)
        if full not in options.measured
        and not (
            source in options.collection_sources
            and context in options.executed_contexts
        )
    )
    if not full_contexts:
        unavailable = ("<no mapped test files>",)
    if unavailable:
        lines_covered = lines_total = branches_covered = branches_total = 0
        branches_partial = 0
        percent = 0.0
        missing = ""
    else:
        context_patterns = [f"^{re.escape(context)}$" for context in full_contexts]
        files = _source_reports(
            options.cov,
            source,
            context_patterns,
            include_collection=source in options.collection_sources,
        )
        file_report = _source_report(files, source)
        summary = cast("dict[str, object]", file_report["summary"])
        lines_covered = cast("int", summary["covered_lines"])
        lines_total = cast("int", summary["num_statements"])
        branches_covered = cast("int", summary.get("covered_branches", 0))
        branches_total = cast("int", summary.get("num_branches", 0))
        branches_partial = cast("int", summary.get("num_partial_branches", 0))
        percent = cast("float", summary["percent_covered"])
        missing = _format_missing(
            cast("list[int]", file_report["missing_lines"]),
            cast("list[list[int]]", file_report.get("missing_branches", [])),
        )
    passed = not unavailable and (
        options.threshold is None
        or not should_fail_under(percent, options.threshold, options.precision)
    )
    return CoverageRow(
        source=source,
        contexts=contexts,
        lines_covered=lines_covered,
        lines_total=lines_total,
        branches_covered=branches_covered,
        branches_total=branches_total,
        branches_partial=branches_partial,
        percent=percent,
        missing=missing,
        unavailable_contexts=unavailable,
        passed=passed,
    )


def _context_path(path: Path, project_root: Path) -> str:
    """Return a test path in the same form used by the pytest plugin."""
    resolved = path.resolve()
    with contextlib.suppress(ValueError):
        return resolved.relative_to(project_root.resolve()).as_posix()
    return resolved.as_posix()


def _source_report(
    files: dict[str, object],
    source: Path,
) -> dict[str, object]:
    """Find a JSON report file entry by its normalized source path.

    Returns:
        The matching file report.

    Raises:
        CoverageReportError: If coverage omitted the source file.
    """
    expected = source.resolve()
    for name, report in files.items():
        if Path(name).resolve() == expected:
            return cast("dict[str, object]", report)
    msg = f"Coverage JSON report omitted source file: {source}"
    raise exc.CoverageReportError(msg)


def _source_reports(
    cov: coverage.Coverage,
    source: Path,
    contexts: Sequence[str],
    *,
    include_collection: bool = False,
) -> dict[str, object]:
    """Generate JSON coverage data for one source and its selected contexts.

    Returns:
        File entries from coverage.py's JSON report.
    """
    with tempfile.TemporaryDirectory() as temporary_directory:
        output_path = Path(temporary_directory) / "coverage.json"
        if include_collection:
            with selected_coverage(
                cov,
                Path(temporary_directory) / ".coverage",
            ) as selected:
                copy_source_data(
                    cov,
                    selected,
                    source,
                    contexts,
                    include_collection=True,
                )
                selected.json_report(
                    morfs=[str(source.resolve())],
                    outfile=str(output_path),
                    pretty_print=False,
                )
        else:
            cov.json_report(
                morfs=[str(source.resolve())],
                outfile=str(output_path),
                contexts=list(contexts),
                pretty_print=False,
            )
        with output_path.open(encoding="utf-8") as rendered:
            result = json.load(rendered)
    return cast("dict[str, object]", result["files"])


def _format_missing(lines: Sequence[int], branches: Sequence[list[int]]) -> str:
    """Format missing statement lines and branch arcs in coverage.py style.

    Returns:
        A comma-separated list of uncovered lines and branch arcs.
    """
    missing_lines = set(lines)
    missing = _compress_lines(missing_lines)
    missing.extend(
        f"{_branch_endpoint(start)}->{_branch_endpoint(end)}"
        for start, end in branches
        if start not in missing_lines
    )
    return ", ".join(missing)


def _compress_lines(lines: Iterable[int]) -> list[str]:
    """Compress sorted missing lines into coverage-style consecutive ranges.

    Returns:
        Formatted line numbers and ranges.
    """
    values = sorted(set(lines))
    if not values:
        return []
    groups: list[str] = []
    start = previous = values[0]
    for line in values[1:]:
        if line != previous + 1:
            groups.append(str(start) if start == previous else f"{start}-{previous}")
            start = line
        previous = line
    groups.append(str(start) if start == previous else f"{start}-{previous}")
    return groups


def _branch_endpoint(line: int) -> str:
    """Render coverage.py's negative branch sentinel as an exit label.

    Returns:
        The line number or ``exit`` label.
    """
    return "exit" if line < 0 else str(line)
