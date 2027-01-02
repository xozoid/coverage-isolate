from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING, Self
from urllib.error import URLError

import pytest

from tools import update_dependencies

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path
    from urllib.request import Request


def _available_uv(command: str) -> str:
    return "/usr/bin/uv"


def _unreachable(request: Request, timeout: float) -> _Response:
    msg = "network unreachable"
    raise URLError(msg)


def test_collect_pins_finds_exact_dependencies_only() -> None:
    text = """\
[project]
dependencies = ["Example_Pkg==1.0", "loose>=2", "wild==3.*"]

[dependency-groups]
dev = ["dev-tool[extra]==4.5; python_version >= '3.12'"]
"""

    pins, names = update_dependencies.collect_pins(text)

    assert pins == {
        "Example_Pkg==1.0": "Example_Pkg>=1.0",
        "dev-tool[extra]==4.5; python_version >= '3.12'": (
            "dev-tool[extra]>=4.5; python_version >= '3.12'"
        ),
    }
    assert names == {
        "Example_Pkg==1.0": "example-pkg",
        "dev-tool[extra]==4.5; python_version >= '3.12'": "dev-tool",
    }


def test_update_pins_changes_only_matching_requirement() -> None:
    text = """\
[project]
dependencies = ["pkg==1.0", "other>=2"]
"""

    updated = update_dependencies.update_pins(text, {"pkg==1.0": "pkg==2.0"})

    assert (
        updated
        == """\
[project]
dependencies = ["pkg==2.0", "other>=2"]
"""
    )


def test_update_pins_rejects_unrelated_toml_changes() -> None:
    text = """\
[project]
dependencies = ["pkg==1.0"]
"""

    with pytest.raises(ValueError, match="Cannot safely rewrite"):
        update_dependencies.update_pins(text, {"missing==1.0": "missing==2.0"})


def test_resolved_pins_uses_locked_version() -> None:
    result = update_dependencies.resolved_pins(
        [{"name": "pkg", "version": "2.3.4"}],
        {"pkg==1.0": "pkg>=1.0"},
        {"pkg==1.0": "pkg"},
    )

    assert result == {"pkg>=1.0": "pkg==2.3.4"}


@pytest.mark.parametrize(
    "packages",
    [
        pytest.param([], id="no-matches"),
        pytest.param(
            [{"name": "pkg", "version": "1"}, {"name": "pkg", "version": "2"}],
            id="multiple-matches",
        ),
    ],
)
def test_resolved_pins_requires_single_locked_version(
    packages: list[dict[str, str]],
) -> None:
    with pytest.raises(ValueError, match="Expected one locked version"):
        update_dependencies.resolved_pins(
            packages,
            {"pkg==1": "pkg>=1"},
            {"pkg==1": "pkg"},
        )


class _Response:
    def __init__(self, url: str) -> None:
        self.url = url

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def _redirect_to(url: str) -> Callable[..., _Response]:
    def fake_urlopen(request: Request, timeout: float) -> _Response:
        assert request.full_url == update_dependencies.VALE_LATEST_URL
        return _Response(url)

    return fake_urlopen


_RELEASE_TAG_URL = "https://github.com/vale-cli/vale/releases/tag/v"


@pytest.fixture
def temporary_project(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[Path, Path]:
    tools_path = tmp_path / "tools"
    tools_path.mkdir()
    monkeypatch.setattr(
        update_dependencies,
        "__file__",
        str(tools_path / "update_dependencies.py"),
    )
    monkeypatch.setattr(update_dependencies.shutil, "which", _available_uv)
    monkeypatch.setattr(update_dependencies, "urlopen", _unreachable)
    manifest = tmp_path / "pyproject.toml"
    manifest.write_text('[project]\ndependencies = ["pkg==1.0"]\n')
    (tmp_path / ".vale.ini").write_text("# version: 3.15.2\nMinAlertLevel = error\n")
    return tmp_path, manifest


def test_main_updates_dependencies_and_vale(
    temporary_project: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root, manifest = temporary_project
    lockfile = root / "uv.lock"
    calls: list[list[str]] = []

    def run(
        command: list[str],
        cwd: Path,
        check: bool,
    ) -> subprocess.CompletedProcess[bytes]:
        calls.append(command)
        if command == ["/usr/bin/uv", "lock", "--upgrade-package", "pkg"]:
            lockfile.write_text(
                '[[package]]\nname = "pkg"\nversion = "2.0"\n',
            )
        return subprocess.CompletedProcess(args=command, returncode=0)

    monkeypatch.setattr(update_dependencies.subprocess, "run", run)
    monkeypatch.setattr(
        update_dependencies,
        "urlopen",
        _redirect_to(f"{_RELEASE_TAG_URL}3.33.2"),
    )

    update_dependencies.main()

    assert 'dependencies = ["pkg==2.0"]' in manifest.read_text()
    assert (root / ".vale.ini").read_text() == (
        "# version: 3.33.2\nMinAlertLevel = error\n"
    )
    assert len(calls) == 4
    assert calls[2] == [
        "/usr/bin/uv",
        "run",
        "--no-sync",
        "taplo",
        "fmt",
        "pyproject.toml",
    ]


def test_latest_vale_version_reads_release_redirect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        update_dependencies,
        "urlopen",
        _redirect_to(f"{_RELEASE_TAG_URL}3.40.0"),
    )

    assert update_dependencies.latest_vale_version() == "3.40.0"


@pytest.mark.parametrize(
    ("fake_urlopen", "reason"),
    [
        (_unreachable, "network unreachable"),
        (
            _redirect_to("https://github.com/vale-cli/vale/releases"),
            "unexpected release URL",
        ),
    ],
)
def test_latest_vale_version_skips_when_undeterminable(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fake_urlopen: Callable[..., _Response],
    reason: str,
) -> None:
    monkeypatch.setattr(update_dependencies, "urlopen", fake_urlopen)

    assert update_dependencies.latest_vale_version() is None
    assert reason in capsys.readouterr().err


@pytest.mark.parametrize("latest", ["3.15.2", "3.9.0"])
def test_update_vale_version_never_downgrades(latest: str) -> None:
    text = "# version: 3.15.2\n"

    assert update_dependencies.update_vale_version(text, latest) == text


def test_update_vale_version_requires_version_line() -> None:
    with pytest.raises(ValueError, match=r"# version: X\.Y\.Z"):
        update_dependencies.update_vale_version("MinAlertLevel = error\n", "3.33.2")


def test_update_vale_keeps_config_when_lookup_fails(
    temporary_project: tuple[Path, Path],
) -> None:
    root, _ = temporary_project
    vale_config = root / ".vale.ini"
    original = vale_config.read_text()

    update_dependencies.update_vale(root)

    assert vale_config.read_text() == original
