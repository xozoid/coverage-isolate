from __future__ import annotations

import importlib.util
import shutil
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest

from coverage_isolate import plugin
from coverage_isolate.plugin_.state import (
    COLLECTION_SOURCES_KEY,
    CONTEXTS_KEY,
    EXECUTED_CONTEXTS_KEY,
    SOURCE_TESTS_KEY,
)
from tests.plugin.helpers import file_contexts, run_pytest, run_report

if TYPE_CHECKING:
    from pathlib import Path

    from tests.helpers import TreePaths, WriteTestTree


def _enabled(_name: str) -> bool:
    return True


def _disabled(_name: str) -> bool:
    return False


pytestmark = pytest.mark.usefixtures("ctrace_core")
requires_xdist = pytest.mark.skipif(
    importlib.util.find_spec("xdist") is None,
    reason="pytest-xdist is optional",
)


@requires_xdist
def test_distributed_coverage_matches_sequential(
    tmp_path: Path,
    data_dir: Path,
) -> None:
    shutil.copytree(data_dir / "projects/lifecycle", tmp_path, dirs_exist_ok=True)
    sequential = run_pytest(tmp_path, "--iso")
    assert sequential.returncode == 0, sequential.stdout + sequential.stderr
    original = run_report(tmp_path)
    distributed = run_pytest(tmp_path, "--iso", "-n", "2")
    assert distributed.returncode == 0, distributed.stdout + distributed.stderr
    combined = run_report(tmp_path)
    original_files = cast("dict[str, dict[str, object]]", original["files"])
    combined_files = cast("dict[str, dict[str, object]]", combined["files"])
    for key in (
        "executed_lines",
        "missing_lines",
        "executed_branches",
        "missing_branches",
    ):
        assert original_files["subject.py"][key] == combined_files["subject.py"][key]
    contexts = file_contexts(combined, "subject.py")
    assert contexts[8] == {"tests/test_first.py", "tests/test_other.py"}
    assert "subject.py      12      0" in distributed.stdout


@requires_xdist
def test_configured_parallelism_is_honored(
    write_test_tree: WriteTestTree[TreePaths],
    data_dir: Path,
) -> None:
    project = write_test_tree().root
    shutil.copytree(data_dir / "projects/lifecycle", project, dirs_exist_ok=True)
    config = project / "pyproject.toml"
    write_test_tree(
        (
            "pyproject.toml",
            config.read_text()
            + """\
[tool.pytest.ini_options]
addopts = ["-n", "2"]
""",
        ),
    )
    result = run_pytest(project, "--iso")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "2 workers" in result.stdout


def test_worker_state_reaches_controller(tmp_path: Path) -> None:
    source = tmp_path / "subject.py"
    test = tmp_path / "test_subject.py"
    worker_stash = pytest.Stash()
    worker_stash[SOURCE_TESTS_KEY] = {source: (test,)}
    worker_stash[COLLECTION_SOURCES_KEY] = frozenset({source})
    worker_stash[EXECUTED_CONTEXTS_KEY] = {test.name}
    worker_stash[CONTEXTS_KEY] = {test.name}
    worker_config = SimpleNamespace(
        getoption=_enabled,
        stash=worker_stash,
        workeroutput={},
    )
    plugin.pytest_sessionfinish(
        cast("pytest.Session", SimpleNamespace(config=worker_config)),
    )
    controller_stash = pytest.Stash()
    controller_stash[EXECUTED_CONTEXTS_KEY] = set()
    controller_stash[CONTEXTS_KEY] = set()
    node = SimpleNamespace(
        config=SimpleNamespace(stash=controller_stash),
        workeroutput=worker_config.workeroutput,
    )
    plugin.pytest_testnodedown(cast("plugin.WorkerNode", node), None)
    plugin.pytest_testnodedown(cast("plugin.WorkerNode", node), None)
    assert controller_stash[SOURCE_TESTS_KEY] == {source: (test,)}
    assert controller_stash[COLLECTION_SOURCES_KEY] == frozenset({source})
    assert controller_stash[EXECUTED_CONTEXTS_KEY] == {test.name}
    assert controller_stash[CONTEXTS_KEY] == {test.name}
    plugin.pytest_testnodedown(cast("plugin.WorkerNode", SimpleNamespace()), None)


def test_worker_collection_started_after_coverage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started: list[str] = []

    def _record_session(_session: pytest.Session) -> None:
        started.append("session")

    monkeypatch.setattr(
        plugin.contexts,
        "start_session",
        _record_session,
    )
    monkeypatch.setattr(
        plugin.contexts,
        "start_collection",
        lambda: started.append("collection"),
    )
    config = SimpleNamespace(getoption=_enabled, workerinput={})
    plugin.pytest_sessionstart(cast("pytest.Session", SimpleNamespace(config=config)))
    assert started == ["session", "collection"]


@requires_xdist
def test_distributed_branch_coverage_matches_sequential(
    write_plugin_project: WriteTestTree[Path],
) -> None:
    project = write_plugin_project(
        (
            "pyproject.toml",
            """\
[tool.coverage.run]
source = ["subject"]
branch = true
[tool.coverage-isolate.test-paths]
"subject.py" = "tests"
""",
        ),
        (
            "subject.py",
            """\
def choose(value):
    if value:
        return 1
    return 2
""",
        ),
        ("conftest.py", "import subject"),
        (
            "tests/test_first.py",
            """\
from subject import choose
def test_first():
    assert choose(True) == 1
""",
        ),
        (
            "tests/test_other.py",
            """\
from subject import choose
def test_other():
    assert choose(False) == 2
""",
        ),
    )
    sequential = run_pytest(project, "--iso")
    assert sequential.returncode == 0, sequential.stdout + sequential.stderr
    original = run_report(project)
    distributed = run_pytest(project, "--iso", "-n", "4")
    assert distributed.returncode == 0, distributed.stdout + distributed.stderr
    combined = run_report(project)
    first = cast("dict[str, dict[str, object]]", original["files"])["subject.py"]
    second = cast("dict[str, dict[str, object]]", combined["files"])["subject.py"]
    for key in (
        "executed_lines",
        "missing_lines",
        "executed_branches",
        "missing_branches",
    ):
        assert first[key] == second[key]
    assert len(cast("list[object]", second["executed_branches"])) == 2
    assert file_contexts(combined, "subject.py")[3] == {"tests/test_first.py"}
    assert file_contexts(combined, "subject.py")[4] == {"tests/test_other.py"}


def test_non_isolated_worker_does_not_report(monkeypatch: pytest.MonkeyPatch) -> None:
    received: list[object] = []
    monkeypatch.setattr(plugin, "finish_session", received.append)
    config = SimpleNamespace(getoption=_disabled, workeroutput={})
    plugin.pytest_sessionfinish(cast("pytest.Session", SimpleNamespace(config=config)))
    assert received == []
    assert config.workeroutput == {}


@pytest.mark.parametrize(
    ("workers", "worker", "expected"),
    [(2, False, False), (2, True, True)],
)
def test_collection_context_respects_distributed_controller(
    monkeypatch: pytest.MonkeyPatch,
    workers: int,
    worker: bool,
    expected: bool,
) -> None:
    if worker:
        monkeypatch.setenv("PYTEST_XDIST_WORKER", "gw0")
    else:
        monkeypatch.delenv("PYTEST_XDIST_WORKER", raising=False)
    started: list[bool] = []
    monkeypatch.setattr(
        plugin.contexts,
        "start_collection",
        lambda: started.append(True),
    )
    config = SimpleNamespace(
        known_args_namespace=SimpleNamespace(iso=True, numprocesses=workers),
    )
    plugin.pytest_start_collection_context(cast("pytest.Config", config))
    assert bool(started) == expected


@pytest.mark.parametrize("worker", [False, True])
def test_worker_early_coverage_does_not_erase_combined_data(
    monkeypatch: pytest.MonkeyPatch,
    worker: bool,
) -> None:
    def do_nothing(_config: pytest.Config, _args: list[str]) -> None:
        pass

    if worker:
        monkeypatch.setenv("PYTEST_XDIST_WORKER", "gw0")
    else:
        monkeypatch.delenv("PYTEST_XDIST_WORKER", raising=False)
    monkeypatch.setattr(
        plugin.plugin_selection,
        "select_source_arguments",
        do_nothing,
    )
    monkeypatch.setattr(plugin.plugin_config, "configure_early", do_nothing)
    options = SimpleNamespace(iso=True, cov_append=False)
    config = cast("pytest.Config", SimpleNamespace(known_args_namespace=options))
    hook = plugin.pytest_load_initial_conftests(config, [])
    next(hook)
    assert options.cov_append is worker
    with pytest.raises(StopIteration):
        next(hook)
    assert options.cov_append is False


@pytest.mark.parametrize("active", [False, True])
def test_save_initial_worker_coverage(
    monkeypatch: pytest.MonkeyPatch,
    active: bool,
) -> None:
    recorded: list[str] = []
    cov = SimpleNamespace(
        stop=lambda: recorded.append("stop"),
        save=lambda: recorded.append("save"),
    )
    monkeypatch.setattr(
        plugin.coverage.Coverage,
        "current",
        lambda: cov if active else None,
    )
    config = SimpleNamespace(getoption=_enabled, workerinput={})
    plugin.pytest_save_worker_initial_coverage(
        cast("pytest.Session", SimpleNamespace(config=config)),
    )
    assert recorded == (["stop", "save"] if active else [])
    config.getoption = _disabled
    plugin.pytest_save_worker_initial_coverage(
        cast("pytest.Session", SimpleNamespace(config=config)),
    )
    plugin.pytest_save_worker_initial_coverage(
        cast(
            "pytest.Session",
            SimpleNamespace(config=SimpleNamespace(getoption=_enabled)),
        ),
    )
