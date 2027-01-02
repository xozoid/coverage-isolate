from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest

from tests.helpers import TreePaths

if TYPE_CHECKING:
    from tests.helpers import WriteTestTree


collect_ignore = ["data"]


def pytest_make_parametrize_id(
    config: pytest.Config,
    val: object,
    argname: str,
) -> str | None:
    if isinstance(val, str):
        first_line = val.splitlines()[0] if val else ""
        prefix = first_line.strip()[:40]
        return prefix + "..." if prefix != val else prefix
    if isinstance(val, dt.date):
        return val.isoformat()
    if isinstance(val, Iterable | Decimal | Path):
        return str(cast("object", val))
    if callable(val):
        name: object = getattr(val, "__name__", None)
        return name if isinstance(name, str) else None
    return None


@pytest.fixture(scope="session")
def data_dir() -> Path:
    """Return the directory containing test data."""
    return Path(__file__).parent / "data"


@pytest.fixture
def write_test_tree(tmp_path: Path) -> WriteTestTree[TreePaths]:
    """Create the requested files and directories in a temporary project.

    Returns:
        A factory that returns the project directory.
    """

    def write(
        *files: str | tuple[str, str],
        directories: tuple[str, ...] = (),
    ) -> TreePaths:
        project = tmp_path / "project"
        project.mkdir(exist_ok=True)
        created_dirs: list[Path] = []
        created_files: list[Path] = []

        def contained_path(name: str) -> Path:
            path = (project / name).resolve()
            if not path.is_relative_to(tmp_path.resolve()):
                msg = f"Test tree path escapes temporary directory: {name}"
                raise ValueError(msg)
            return path

        for directory in directories:
            path = contained_path(directory)
            path.mkdir(parents=True, exist_ok=True)
            created_dirs.append(path)
        for entry in files:
            name, contents = (entry, None) if isinstance(entry, str) else entry
            path = contained_path(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            if contents is None:
                path.touch()
            else:
                path.write_text(contents, encoding="utf-8")
            created_files.append(path)
        return TreePaths(project, tuple(created_files), tuple(created_dirs))

    return write
