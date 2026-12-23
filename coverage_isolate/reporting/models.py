"""Models for isolated coverage reports."""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path


@dataclass(frozen=True)
class CoverageRow:
    """Coverage statistics for one source file and its selected test contexts."""

    source: Path
    contexts: tuple[str, ...]
    lines_covered: int
    lines_total: int
    branches_covered: int
    branches_total: int
    branches_partial: int
    percent: float
    missing: str
    unavailable_contexts: tuple[str, ...]
    passed: bool


@dataclass(frozen=True)
class CollectionInfo:
    """Successfully imported sources and test files with executed calls."""

    sources: frozenset[Path]
    executed_contexts: frozenset[str]


@dataclass(frozen=True)
class CoverageReport:
    """Rows and overall threshold result for isolated coverage."""

    rows: tuple[CoverageRow, ...]
    passed: bool
    threshold: float | None
    precision: int
    collection_sources: frozenset[Path] = frozenset()

    def format(self) -> str:
        """Format isolated coverage rows as a deterministic table.

        Returns:
            A table with one row per source file.
        """
        output = io.StringIO()
        name_width = max((len(str(row.source)) for row in self.rows), default=6)
        output.write(
            f"{'Name':<{name_width}}  Stmts  Miss  Branch  BrPart  Cover  Missing\n",
        )
        for row in self.rows:
            missing_lines = row.lines_total - row.lines_covered
            missing = row.missing
            if row.unavailable_contexts:
                unavailable = ", ".join(row.unavailable_contexts)
                missing = f"context unavailable: {unavailable}"
            output.write(
                f"{row.source!s:<{name_width}}  {row.lines_total:>5}  "
                f"{missing_lines:>4}  {row.branches_total:>6}  "
                f"{row.branches_partial:>6}  "
                f"{row.percent:>{self.precision + 4}.{self.precision}f}%  "
                f"{missing}\n",
            )
        if self.threshold is not None:
            output.write(
                f"Per-file threshold: {self.threshold:.{self.precision}f}%\n",
            )
        return output.getvalue()
