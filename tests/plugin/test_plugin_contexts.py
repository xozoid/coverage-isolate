"""Tests for pytest plugin options."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest
from pluggy import Result

from coverage_isolate import plugin
from coverage_isolate.plugin import (
    pytest_runtest_protocol,
    pytest_sessionstart,
)
from coverage_isolate.plugin_ import contexts as coverage_contexts
from coverage_isolate.plugin_ import state as plugin_state

if TYPE_CHECKING:
    import coverage

    from tests.plugin.conftest import PluginConfig

pytestmark = pytest.mark.usefixtures("ctrace_core")


def test_sessionstart_stores_active_coverage_and_contexts(
    plugin_config: PluginConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Coverage:
        config = SimpleNamespace(data_file=".coverage")

        @staticmethod
        def sys_info() -> list[tuple[str, str]]:
            return [("core", "CTracer")]

    monkeypatch.setattr(coverage_contexts.coverage.Coverage, "current", Coverage)
    session = SimpleNamespace(config=plugin_config)

    pytest_sessionstart(cast("pytest.Session", session))

    assert plugin_state.COVERAGE_KEY in plugin_config.stash
    assert plugin_config.stash[plugin_state.CONTEXTS_KEY] == set()


def test_sessionstart_rejects_sysmon_coverage_engine(
    plugin_config: PluginConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Coverage:
        @staticmethod
        def sys_info() -> list[tuple[str, str]]:
            return [("core", "SysMonitor")]

    monkeypatch.setattr(coverage_contexts.coverage.Coverage, "current", Coverage)
    session = SimpleNamespace(config=plugin_config)

    with pytest.raises(
        pytest.UsageError,
        match=r"cannot use coverage.py's sysmon core",
    ):
        pytest_sessionstart(cast("pytest.Session", session))


def test_sessionstart_rejects_inactive_coverage(
    plugin_config: PluginConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(coverage_contexts.coverage.Coverage, "current", lambda: None)
    session = SimpleNamespace(config=plugin_config)

    with pytest.raises(pytest.UsageError, match="requires active pytest-cov"):
        pytest_sessionstart(cast("pytest.Session", session))


def test_sessionstart_does_nothing_when_isolation_is_disabled(
    plugin_config: PluginConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plugin_config.iso = False
    monkeypatch.setattr(
        coverage_contexts.coverage.Coverage,
        "current",
        lambda: pytest.fail("coverage should not be queried"),
    )
    session = SimpleNamespace(config=plugin_config)

    pytest_sessionstart(cast("pytest.Session", session))

    assert plugin_state.COVERAGE_KEY not in plugin_config.stash


def test_runtest_protocol_is_a_noop_when_disabled(
    plugin_config: PluginConfig,
    item: pytest.Item,
) -> None:
    plugin_config.iso = False

    hook = pytest_runtest_protocol(item, None)
    next(hook)
    with pytest.raises(StopIteration):
        next(hook)


def test_runtest_protocol_switches_and_resets_test_file_context(
    item: pytest.Item,
    contexts: list[str],
) -> None:
    hook = pytest_runtest_protocol(item, None)
    next(hook)
    assert contexts == ["tests/test_sample.py"]
    hook.close()
    assert contexts == ["tests/test_sample.py", ""]


def test_runtest_protocol_records_expected_context_for_session_validation(
    item: pytest.Item,
    contexts: list[str],
) -> None:
    item.config.stash[plugin_state.CONTEXTS_KEY] = set()
    hook = pytest_runtest_protocol(item, None)

    next(hook)
    hook.close()

    assert item.config.stash[plugin_state.CONTEXTS_KEY] == {"tests/test_sample.py"}


def test_runtest_protocol_uses_absolute_context_outside_root(
    item: pytest.Item,
    contexts: list[str],
) -> None:
    item.path = item.config.rootpath.parent / "external" / "test_sample.py"
    hook = pytest_runtest_protocol(item, None)

    next(hook)

    assert contexts == [item.path.resolve().as_posix()]


def test_runtest_protocol_rejects_missing_coverage(
    item: pytest.Item,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def current_coverage() -> None:
        return None

    monkeypatch.setattr(
        coverage_contexts.coverage.Coverage,
        "current",
        current_coverage,
    )
    hook = pytest_runtest_protocol(item, None)
    with pytest.raises(pytest.UsageError, match=r"requires active coverage"):
        next(hook)


def test_runtest_protocol_resets_context_when_test_raises(
    item: pytest.Item,
    contexts: list[str],
) -> None:
    hook = pytest_runtest_protocol(item, None)
    next(hook)
    with pytest.raises(RuntimeError, match="test failure"):
        hook.throw(RuntimeError("test failure"))
    assert contexts == ["tests/test_sample.py", ""]


@pytest.mark.parametrize("coverage_active", [False, True])
def test_start_collection_selects_collection_context(
    monkeypatch: pytest.MonkeyPatch,
    coverage_active: bool,
) -> None:
    recorded: list[str] = []

    class Coverage:
        switch_context = recorded.append

    monkeypatch.setattr(
        coverage_contexts.coverage.Coverage,
        "current",
        lambda: Coverage() if coverage_active else None,
    )

    coverage_contexts.start_collection()

    assert recorded == ([plugin_state.COLLECTION_CONTEXT] if coverage_active else [])


def test_finish_collection_records_imported_modules(
    plugin_config: PluginConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded: list[str] = []

    class Coverage:
        switch_context = recorded.append

    monkeypatch.setitem(sys.modules, "missing_module_for_test", None)
    plugin_config.stash[plugin_state.COVERAGE_KEY] = cast(
        "coverage.Coverage",
        Coverage(),
    )
    session = cast("pytest.Session", SimpleNamespace(config=plugin_config))

    coverage_contexts.finish_collection(session)

    assert recorded == [""]
    assert (
        Path(__file__).resolve()
        in plugin_config.stash[plugin_state.COLLECTION_SOURCES_KEY]
    )


@pytest.mark.parametrize(
    ("when", "outcome", "recorded"),
    [
        ("call", "passed", True),
        ("call", "failed", True),
        ("call", "skipped", False),
        ("setup", "passed", False),
    ],
)
def test_record_test_call_tracks_only_executed_calls(
    item: pytest.Item,
    plugin_config: PluginConfig,
    when: str,
    outcome: str,
    recorded: bool,
) -> None:
    plugin_config.stash[plugin_state.EXECUTED_CONTEXTS_KEY] = set()
    report = cast(
        "pytest.TestReport",
        SimpleNamespace(when=when, skipped=outcome == "skipped"),
    )

    coverage_contexts.record_test_call(item, report)

    assert plugin_config.stash[plugin_state.EXECUTED_CONTEXTS_KEY] == (
        {"tests/test_sample.py"} if recorded else set()
    )


def test_pytest_report_hook_records_executed_test_call(
    item: pytest.Item,
    plugin_config: PluginConfig,
) -> None:
    plugin_config.stash[plugin_state.EXECUTED_CONTEXTS_KEY] = set()
    test_report = cast("pytest.TestReport", SimpleNamespace(when="call", skipped=False))
    hook = plugin.pytest_runtest_makereport(
        item,
        cast("pytest.CallInfo[None]", object()),
    )
    next(hook)

    with pytest.raises(StopIteration):
        hook.send(Result(test_report, None))

    assert plugin_config.stash[plugin_state.EXECUTED_CONTEXTS_KEY] == {
        "tests/test_sample.py",
    }


def test_record_test_call_does_nothing_without_isolation(item: pytest.Item) -> None:
    report = cast("pytest.TestReport", SimpleNamespace(when="call", skipped=False))

    coverage_contexts.record_test_call(item, report)

    assert plugin_state.EXECUTED_CONTEXTS_KEY not in item.config.stash
