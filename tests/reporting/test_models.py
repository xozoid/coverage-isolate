from __future__ import annotations

from coverage_isolate.reporting import CoverageReport


def test_report_without_threshold_has_no_threshold_footer() -> None:
    report = CoverageReport((), passed=True, threshold=None, precision=2)

    formatted = report.format()

    assert "Per-file threshold" not in formatted
