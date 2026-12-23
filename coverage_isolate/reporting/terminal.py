"""Render isolated coverage with coverage.py's terminal reporter."""

from __future__ import annotations

import io
import re
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import coverage

from coverage_isolate.reporting.collection import copy_source_data

if TYPE_CHECKING:
    from coverage_isolate.reporting.models import CoverageReport


def format_terminal_report(
    cov: coverage.Coverage,
    report: CoverageReport,
    *,
    config_file: str | bool,
) -> str:
    """Render each source using its own contexts through coverage.py.

    Returns:
        Coverage.py's table followed by isolated coverage diagnostics.
    """
    static_context = cov.get_option("run:context")
    output = io.StringIO()
    with tempfile.TemporaryDirectory() as temporary_directory:
        selected = coverage.Coverage(
            data_file=str(Path(temporary_directory) / ".coverage"),
            config_file=config_file,
        )
        selected.set_option("report:contexts", None)
        for row in report.rows:
            contexts = (
                (f"{static_context}|{context}" if static_context else context)
                for context in row.contexts
            )
            patterns = [f"^{re.escape(context)}$" for context in contexts]
            copy_source_data(
                cov,
                selected,
                row.source,
                patterns,
                include_collection=row.source in report.collection_sources,
            )
        selected.report(morfs=[str(row.source) for row in report.rows], file=output)
    for row in report.rows:
        if row.unavailable_contexts:
            print(
                f"{row.source}: context unavailable: "
                f"{', '.join(row.unavailable_contexts)}",
                file=output,
            )
    if report.threshold is not None:
        print(
            f"Per-file threshold: {report.threshold:.{report.precision}f}%",
            file=output,
        )
        for row in report.rows:
            if not row.passed and not row.unavailable_contexts:
                print(
                    f"FAIL: {row.source}: coverage "
                    f"{row.percent:.{report.precision}f}% is below the "
                    f"{report.threshold:.{report.precision}f}% threshold",
                    file=output,
                )
    return output.getvalue()
