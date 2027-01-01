#!/bin/env python
"""Update exact-pinned Python dependencies and the pinned Vale release."""

from __future__ import annotations

import json
import re
import shutil
import subprocess  # ruff: ignore[suspicious-subprocess-import]
import sys
import tomllib
from pathlib import Path
from typing import cast
from urllib.request import Request, urlopen

VALE_LATEST_URL = "https://github.com/vale-cli/vale/releases/latest"
_VALE_TAG_PATTERN = re.compile(r"/releases/tag/v(\d+(?:\.\d+)*)$")
_VALE_VERSION_LINE = re.compile(r"^# version: *(\d+(?:\.\d+)*)$", re.MULTILINE)


def replace_requirements(text: str, replacements: dict[str, str]) -> str:
    """Replace requirement strings while preserving TOML layout.

    Returns:
        TOML text with the requested replacements.

    Raises:
        ValueError: If a requirement cannot be found in the TOML source.
    """
    for old, new in replacements.items():
        forms = [
            (json.dumps(old, ensure_ascii=False), json.dumps(new, ensure_ascii=False)),
        ]
        if "'" not in old and "'" not in new:
            forms.append((f"'{old}'", f"'{new}'"))
        if not any(old_literal in text for old_literal, _ in forms):
            msg = f"Cannot safely rewrite requirement: {old}"
            raise ValueError(msg)
        for old_literal, new_literal in forms:
            text = text.replace(old_literal, new_literal)
    return text


def _requirements(project: dict[str, object]) -> list[list[object]]:
    project_data = cast("dict[str, object]", project["project"])
    collections = [cast("list[object]", project_data.get("dependencies", []))]
    optional = cast(
        "dict[str, list[object]]",
        project_data.get("optional-dependencies", {}),
    )
    collections.extend(optional.values())
    groups = cast("dict[str, list[object]]", project.get("dependency-groups", {}))
    collections.extend(groups.values())
    return collections


def collect_pins(text: str) -> tuple[dict[str, str], dict[str, str]]:
    """Find exact pins and normalized package names indexed by requirement.

    Returns:
        Replacements and normalized package names indexed by requirement.
    """
    project = tomllib.loads(text)
    pins: dict[str, str] = {}
    names: dict[str, str] = {}
    for requirements in _requirements(project):
        for requirement in requirements:
            if not isinstance(requirement, str):
                continue
            match = re.fullmatch(
                r"\s*([A-Za-z0-9][A-Za-z0-9._-]*(?:\[[^\]]+\])?)\s*==\s*"
                r"([^\s;,]+)\s*(;.*)?",
                requirement,
            )
            if match is None or match[2].endswith(".*"):
                continue
            name = re.sub(r"[-_.]+", "-", match[1].split("[", 1)[0]).lower()
            pins[requirement] = requirement.replace("==", ">=", 1)
            names[requirement] = name
    return pins, names


def update_pins(text: str, replacements: dict[str, str]) -> str:
    """Rewrite requirements and ensure no other TOML values changed.

    Returns:
        Updated TOML text.

    Raises:
        ValueError: If unrelated TOML values changed.
    """
    expected = tomllib.loads(text)
    for requirements in _requirements(expected):
        for index, requirement in enumerate(requirements):
            if isinstance(requirement, str) and requirement in replacements:
                requirements[index] = replacements[requirement]
    rewritten = replace_requirements(text, replacements)
    if tomllib.loads(rewritten) != expected:
        msg = "Rewriting dependencies would change unrelated TOML values"
        raise ValueError(msg)
    return rewritten


def resolved_pins(
    packages: list[dict[str, str]],
    pins: dict[str, str],
    names: dict[str, str],
) -> dict[str, str]:
    """Find each relaxed requirement's single locked version.

    Returns:
        Replacements from relaxed requirements to exact requirements.

    Raises:
        ValueError: If a package has zero or multiple locked versions.
    """
    versions: dict[str, set[str]] = {}
    for package in packages:
        if "version" in package:
            versions.setdefault(package["name"], set()).add(package["version"])
    exact: dict[str, str] = {}
    for requirement, name in names.items():
        resolved = versions.get(name, set())
        if len(resolved) != 1:
            msg = f"Expected one locked version for {name}, found {sorted(resolved)}"
            raise ValueError(msg)
        exact[pins[requirement]] = re.sub(
            r">=\s*[^\s;,]+",
            f"=={next(iter(resolved))}",
            pins[requirement],
            count=1,
        )
    return exact


def run_sync_hook(uv: str, root: Path) -> None:
    """Retry the sync hook once when its first run modifies files."""
    command = [uv, "run", "--no-sync", "prek", "run", "--all-files", "sync-with-uv"]
    result = subprocess.run(command, cwd=root, check=False)  # ruff: ignore[subprocess-without-shell-equals-true]
    if result.returncode:
        subprocess.run(command, cwd=root, check=True)  # ruff: ignore[subprocess-without-shell-equals-true]


def latest_vale_version() -> str | None:
    """Find the latest Vale release from GitHub's latest-release redirect.

    Returns:
        The latest version, or None if it can't be determined.
    """
    request = Request(VALE_LATEST_URL, method="HEAD")
    try:
        with urlopen(request, timeout=30) as response:  # ruff: ignore[suspicious-url-open-usage]
            final_url = cast("str", response.url)
    except OSError as error:
        print(f"Skipping Vale update: {error}", file=sys.stderr)  # ruff: ignore[print]
        return None
    match = _VALE_TAG_PATTERN.search(final_url)
    if match is None:
        print(  # ruff: ignore[print]
            f"Skipping Vale update: unexpected release URL {final_url}",
            file=sys.stderr,
        )
        return None
    return match[1]


def update_vale_version(text: str, latest: str) -> str:
    """Raise the `# version:` line in Vale's config to a newer release.

    Returns:
        The config text, unchanged unless `latest` is newer.

    Raises:
        ValueError: If the config has no `# version:` line.
    """
    match = _VALE_VERSION_LINE.search(text)
    if match is None:
        msg = '.vale.ini must contain a "# version: X.Y.Z" line'
        raise ValueError(msg)

    def parts(version: str) -> tuple[int, ...]:
        return tuple(int(part) for part in version.split("."))

    if parts(latest) <= parts(match[1]):
        return text
    return f"{text[: match.start(1)]}{latest}{text[match.end(1) :]}"


def update_vale(root: Path) -> None:
    """Update the pinned Vale release when the latest one can be determined."""
    latest = latest_vale_version()
    if latest is None:
        return
    config = root / ".vale.ini"
    text = config.read_text(encoding="utf-8")
    config.write_text(update_vale_version(text, latest), encoding="utf-8")


def main() -> None:
    """Resolve all exact pins, synchronize hook revisions, and update Vale.

    Raises:
        SystemExit: If uv is unavailable.
    """
    root = Path(__file__).resolve().parent.parent
    uv = shutil.which("uv")
    if uv is None:
        msg = "uv is required"
        raise SystemExit(msg)
    manifest = root / "pyproject.toml"
    lockfile = root / "uv.lock"
    original_manifest = manifest.read_bytes()
    original_lock = lockfile.read_bytes() if lockfile.exists() else None
    completed = False
    try:
        text = original_manifest.decode("utf-8")
        pins, names = collect_pins(text)
        relaxed = update_pins(text, pins)
        manifest.write_text(relaxed, encoding="utf-8")
        command = [uv, "lock"]
        for name in sorted(set(names.values())):
            command.extend(["--upgrade-package", name])
        subprocess.run(command, cwd=root, check=True)  # ruff: ignore[subprocess-without-shell-equals-true]
        with lockfile.open("rb") as file:
            lock = tomllib.load(file)
        exact = resolved_pins(lock["package"], pins, names)
        manifest.write_text(update_pins(relaxed, exact), encoding="utf-8")
        subprocess.run([uv, "lock"], cwd=root, check=True)  # ruff: ignore[subprocess-without-shell-equals-true]
        completed = True
    finally:
        if not completed:
            manifest.write_bytes(original_manifest)
            if original_lock is None:
                lockfile.unlink(missing_ok=True)
            else:
                lockfile.write_bytes(original_lock)
    subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true]
        [uv, "run", "--no-sync", "taplo", "fmt", "pyproject.toml"],
        cwd=root,
        check=True,
    )
    run_sync_hook(uv, root)
    update_vale(root)


if __name__ == "__main__":
    main()
