from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.plugin.helpers import run_pytest

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path


@pytest.mark.usefixtures("coverage_core")
@pytest.mark.parametrize(
    ("project", "flags", "succeeds"),
    [
        ("passes", [], True),
        ("passes", ["--cov"], True),
        ("passes", ["--cov", "--iso"], True),
        ("fails-iso", [], True),
        ("fails-iso", ["--cov"], True),
        pytest.param(
            "fails-iso",
            ["--cov", "--iso"],
            False,
            marks=pytest.mark.xfail(
                strict=True,
                raises=AssertionError,
                reason="Per-file isolation reporting is not implemented yet",
            ),
        ),
        ("fails-cov", [], True),
        ("fails-cov", ["--cov"], False),
        ("fails-cov", ["--cov", "--iso"], False),
    ],
)
def test_projects_end_to_end(
    project: str,
    flags: Iterable[str],
    succeeds: bool,
    copied_project: Path,
) -> None:
    result = run_pytest(copied_project, *flags)

    if "cannot use coverage.py's sysmon core" in result.stderr:
        pytest.skip("sysmon is rejected for isolated coverage")
    if result.returncode not in {0, 1}:
        pytest.fail(
            f"pytest exited with {result.returncode}:\n{result.stdout}{result.stderr}",
        )
    assert result.returncode == (0 if succeeds else 1), result.stdout + result.stderr
