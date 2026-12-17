"""Tests for pytest plugin options."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest

from coverage_isolate.plugin import (
    pytest_runtest_protocol,
    pytest_sessionstart,
)
from coverage_isolate.plugin_ import contexts as coverage_contexts
from coverage_isolate.plugin_ import state as plugin_state

if TYPE_CHECKING:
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
