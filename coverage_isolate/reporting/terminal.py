"""Render isolated coverage with coverage.py's terminal reporter."""

from __future__ import annotations

import io
import re
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import coverage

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
    data = cov.get_data()
    measured_names = {Path(name).resolve(): name for name in data.measured_files()}
    static_context = cov.get_option("run:context")
    output = io.StringIO()
    with tempfile.TemporaryDirectory() as temporary_directory:
        selected = coverage.Coverage(
            data_file=str(Path(temporary_directory) / ".coverage"),
            config_file=config_file,
        )
        selected_data = selected.get_data()
        try:
            for row in report.rows:
                contexts = (
                    (f"{static_context}|{context}" if static_context else context)
                    for context in row.contexts
                )
                patterns = [f"^{re.escape(context)}$" for context in contexts]
                data.set_query_contexts(patterns or ["(?!)"])
                filename = measured_names.get(row.source.resolve(), str(row.source))
                if data.has_arcs():
                    selected_data.add_arcs({filename: data.arcs(filename) or []})
                else:
                    selected_data.add_lines({filename: data.lines(filename) or []})
        finally:
            data.set_query_contexts(None)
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
    return output.getvalue()
