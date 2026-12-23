from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Iterable
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from pathlib import Path


def run_pytest(
    root: Path,
    *args: str,
    coverage_file: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run pytest in a temporary project and capture its output.

    Returns:
        The completed pytest process.
    """
    environment = os.environ.copy()
    environment.pop("COVERAGE_FILE", None)
    if coverage_file is not None:
        environment["COVERAGE_FILE"] = str(coverage_file)
    # Arguments are controlled by these tests.
    # ruff: ignore[subprocess-without-shell-equals-true]
    return subprocess.run(
        [sys.executable, "-m", "pytest", *args],
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
        env=environment,
    )


def run_report(root: Path) -> dict[str, object]:
    """Run coverage json in a temporary project and load its output.

    Returns:
        The JSON coverage report
    """
    subprocess.run(
        [sys.executable, "-m", "coverage", "json", "--show-contexts", "--fail-under=0"],
        cwd=root,
        check=True,
        env={**os.environ, "COVERAGE_FILE": str(root / ".coverage-isolate")},
    )
    report = root / "coverage.json"
    return json.loads(report.read_text(encoding="utf-8"))


def file_contexts(result: dict[str, object], name: str) -> dict[int, set[str]]:
    files = cast("dict[str, object]", result["files"])
    assert isinstance(files, dict)

    file = cast("dict[str, object]", files[name])
    assert isinstance(file, dict)

    contexts = cast("dict[str, object]", file["contexts"])
    assert isinstance(contexts, dict)

    return {
        int(k): {str(v) for v in cast("list[str]", values) if v}
        for k, values in contexts.items()
        if isinstance(values, Iterable)
    }
