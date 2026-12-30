from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from tests.helpers import TreePaths, WriteTestTree


def test_write_test_tree_writes_file_contents(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    tree = write_test_tree(
        ("nested/example.py", "value = 1"),
        directories=("empty/nested",),
    )

    assert tree.files == (tree.root / "nested/example.py",)
    assert tree.files[0].read_text(encoding="utf-8") == "value = 1"
    assert tree.dirs == (tree.root / "empty/nested",)
    assert tree.dirs[0].is_dir()


def test_write_test_tree_creates_empty_files_in_tmp_path(
    write_test_tree: WriteTestTree[TreePaths],
    tmp_path: Path,
) -> None:
    tree = write_test_tree("nested/empty.py")

    assert tree.root == tmp_path / "project"
    assert not tree.files[0].read_text(encoding="utf-8")


def test_write_test_tree_returns_paths_in_input_order(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    tree = write_test_tree(
        "second.py",
        ("first.py", "content"),
        "second.py",
        directories=("two", "one", "two"),
    )

    assert tree.files == (
        tree.root / "second.py",
        tree.root / "first.py",
        tree.root / "second.py",
    )
    assert tree.dirs == (tree.root / "two", tree.root / "one", tree.root / "two")


def test_write_test_tree_allows_paths_outside_project_within_tmp_path(
    write_test_tree: WriteTestTree[TreePaths],
    tmp_path: Path,
) -> None:
    tree = write_test_tree("../outside.txt", directories=("../outside-dir",))

    assert tree.files == (tmp_path / "outside.txt",)
    assert tree.files[0].is_file()
    assert tree.dirs == (tmp_path / "outside-dir",)
    assert tree.dirs[0].is_dir()


def test_write_test_tree_rejects_file_outside_tmp_path(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    with pytest.raises(ValueError, match="escapes temporary directory"):
        write_test_tree("../../escape")


def test_write_test_tree_rejects_directory_outside_tmp_path(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    with pytest.raises(ValueError, match="escapes temporary directory"):
        write_test_tree(directories=("../../escape",))


def test_write_test_tree_rejects_symlink_escape(
    write_test_tree: WriteTestTree[TreePaths],
    tmp_path: Path,
) -> None:
    project = write_test_tree().root
    (project / "linked").symlink_to(tmp_path.parent, target_is_directory=True)

    with pytest.raises(ValueError, match="escapes temporary directory"):
        write_test_tree("linked/escape.txt")


class CallableInstance:
    def __call__(self) -> int:
        return 1


@pytest.mark.parametrize("value", [CallableInstance(), partial(int, "1")])
def test_unnamed_callable_uses_default_id(
    value: Callable[[], int],
    request: pytest.FixtureRequest,
) -> None:
    assert request.node.name.startswith("test_unnamed_callable_uses_default_id[value")
    assert value() == 1
