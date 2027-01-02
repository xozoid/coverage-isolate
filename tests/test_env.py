from __future__ import annotations

import os
import re
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[1]
_VALE_VERSION_PATTERN = re.compile(r"^# version: *(\S+)$", re.MULTILINE)


def _vale_version() -> str:
    match = _VALE_VERSION_PATTERN.search(
        (_REPO / ".vale.ini").read_text(encoding="utf-8"),
    )
    assert match is not None
    return match.group(1)


def _write_executable(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


def _fake_vale(version: str) -> str:
    return f'#!/bin/sh\n[ "$1" = --version ] && echo "vale version {version}"\nexit 0\n'


class _Checkout:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.binaries = root / "bin"
        self.vale = root / ".venv/bin/vale"
        self.environment = {
            **os.environ,
            "PATH": f"{self.binaries}:{os.environ['PATH']}",
        }

    def run_env(self, *, check: bool = True) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true]
            ["/bin/sh", str(self.root / "tools/env.sh")],
            cwd=self.root,
            env=self.environment,
            check=check,
            capture_output=True,
            text=True,
        )


@pytest.fixture
def checkout(tmp_path: Path) -> _Checkout:
    """Return a Git checkout with env.sh and stubbed external commands.

    Returns:
        The checkout, with `curl` stubbed to fail so no test downloads Vale.

    """
    root = tmp_path / 'checkout $HOME `false` "quoted" \\path'
    root.mkdir()
    git = shutil.which("git")
    assert git is not None
    subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true]
        [git, "init", "-q", str(root)],
        check=True,
    )
    (root / "tools").mkdir()
    shutil.copyfile(_REPO / "tools/env.sh", root / "tools/env.sh")
    shutil.copyfile(_REPO / ".vale.ini", root / ".vale.ini")
    result = _Checkout(root)
    result.binaries.mkdir()
    for name in ("uv", "npm"):
        (result.binaries / name).symlink_to("/bin/true")
    (result.binaries / "curl").symlink_to("/bin/false")
    result.vale.parent.mkdir(parents=True)
    (result.vale.parent / "activate").write_text(
        "export TEMPLATE_ACTIVATED=yes\n",
        encoding="utf-8",
    )
    return result


def test_env_setup_escapes_checkout_path(checkout: _Checkout) -> None:
    _write_executable(checkout.vale, _fake_vale(_vale_version()))
    checkout.run_env()

    result = subprocess.run(
        ["/bin/sh", "-c", '. ./.env && printf "%s" "$TEMPLATE_ACTIVATED"'],
        cwd=checkout.root,
        env=checkout.environment,
        check=True,
        capture_output=True,
        text=True,
    )

    assert result.stdout == "yes"


def test_env_setup_replaces_vale_with_other_version(
    checkout: _Checkout,
    tmp_path: Path,
) -> None:
    version = _vale_version()
    _write_executable(checkout.vale, _fake_vale("3.15.2"))
    pinned = tmp_path / "vale"
    _write_executable(pinned, _fake_vale(version))
    archive = tmp_path / "vale.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(pinned, arcname="vale")
    (checkout.binaries / "curl").unlink()
    _write_executable(checkout.binaries / "curl", f'#!/bin/sh\ncat "{archive}"\n')

    checkout.run_env()

    result = subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true]
        [str(checkout.vale), "--version"],
        check=True,
        capture_output=True,
        text=True,
    )
    assert result.stdout == f"vale version {version}\n"


def test_env_setup_requires_vale_version_in_config(checkout: _Checkout) -> None:
    (checkout.root / ".vale.ini").write_text(
        "MinAlertLevel = error\n",
        encoding="utf-8",
    )

    result = checkout.run_env(check=False)

    assert result.returncode == 1
    assert '"# version: X.Y.Z"' in result.stderr
