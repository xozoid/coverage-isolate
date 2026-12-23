from __future__ import annotations

import shutil
from typing import TYPE_CHECKING

import pytest

from coverage_isolate.plugin_.state import COLLECTION_CONTEXT
from tests.plugin.helpers import file_contexts, run_pytest, run_report

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize(
    ("project", "expected_add", "expected_subtract", "exit_code"),
    [
        (
            "passes",
            {
                1: {COLLECTION_CONTEXT},
                2: {"tests/test_add.py", "tests/test_subtract.py"},
            },
            {
                1: {COLLECTION_CONTEXT},
                4: {COLLECTION_CONTEXT},
                5: {"tests/test_subtract.py"},
            },
            0,
        ),
        (
            "fails-iso",
            {1: {COLLECTION_CONTEXT}, 2: {"tests/test_subtract.py"}},
            {
                1: {COLLECTION_CONTEXT},
                4: {COLLECTION_CONTEXT},
                5: {"tests/test_subtract.py"},
            },
            1,
        ),
        (
            "fails-cov",
            {1: {COLLECTION_CONTEXT}, 2: {"tests/test_add.py"}},
            dict[int, set[str]](),
            1,
        ),
    ],
)
def test_per_file_contexts(
    copied_project: Path,
    coverage_core: str,
    expected_add: dict[int, set[str]],
    expected_subtract: dict[int, set[str]],
    exit_code: int,
) -> None:
    run = run_pytest(copied_project, "--cov", "--iso")

    if (
        coverage_core == "sysmon"
        and "cannot use coverage.py's sysmon core" in run.stderr
    ):
        assert run.returncode != 0
        return
    assert run.returncode == exit_code, run.stdout + run.stderr
    if coverage_core == "sysmon" and "no-sysmon)" in run.stdout + run.stderr:
        pytest.skip("coverage.py cannot use sysmon for this configuration")
    result = run_report(copied_project)

    init = file_contexts(result, "mock/__init__.py")
    assert init == {}

    assert file_contexts(result, "mock/add.py") == expected_add
    assert file_contexts(result, "mock/subtract.py") == expected_subtract


@pytest.mark.usefixtures("ctrace_core")
def test_fixture_lifecycle_and_shared_lines_have_file_contexts(
    tmp_path: Path,
    data_dir: Path,
) -> None:
    shutil.copytree(data_dir / "projects/lifecycle", tmp_path, dirs_exist_ok=True)

    run = run_pytest(tmp_path, "--iso", "--cov-report=")

    assert run.returncode == 0, run.stdout + run.stderr
    contexts = file_contexts(run_report(tmp_path), "subject.py")
    assert contexts[2] == {"tests/test_first.py"}
    assert contexts[5] == {"tests/test_first.py"}
    assert contexts[8] == {"tests/test_first.py", "tests/test_other.py"}
    assert contexts[11] == {"tests/test_first.py", "tests/test_other.py"}
    assert contexts[14] == {"tests/test_first.py"}
    assert contexts[17] == {"tests/test_first.py"}
