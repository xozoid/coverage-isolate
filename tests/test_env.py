from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path


def test_env_setup_escapes_checkout_path(tmp_path: Path) -> None:
    repo = tmp_path / 'checkout $HOME `false` "quoted" \\path'
    repo.mkdir()
    git = shutil.which("git")
    assert git is not None
    subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true]
        [git, "init", "-q", str(repo)],
        check=True,
    )
    tools = repo / "tools"
    tools.mkdir()
    script = tools / "env.sh"
    shutil.copyfile(Path(__file__).resolve().parents[1] / "tools/env.sh", script)
    binaries = repo / "bin"
    binaries.mkdir()
    for name in ("uv", "vale", "npm"):
        (binaries / name).symlink_to("/bin/true")
    activation = repo / ".venv/bin/activate"
    activation.parent.mkdir(parents=True)
    activation.write_text("export TEMPLATE_ACTIVATED=yes\n")
    environment = {**os.environ, "PATH": f"{binaries}:{os.environ['PATH']}"}
    subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true]
        ["/bin/sh", str(script)],
        cwd=repo,
        env=environment,
        check=True,
    )

    result = subprocess.run(
        ["/bin/sh", "-c", '. ./.env && printf "%s" "$TEMPLATE_ACTIVATED"'],
        cwd=repo,
        env=environment,
        check=True,
        capture_output=True,
        text=True,
    )

    assert result.stdout == "yes"
