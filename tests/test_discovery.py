from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from coverage_isolate.discovery import discover_sources
from coverage_isolate.exceptions import SourceDiscoveryError

if TYPE_CHECKING:
    from collections.abc import Iterator

    from tests.helpers import TreePaths, WriteTestTree


def test_discover_sources_accepts_individual_file(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    project, files, _ = write_test_tree("src/one.py")
    result = discover_sources(project, files)
    assert result == files


def test_discover_sources_recurses_and_sorts_directory(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    project, files, _ = write_test_tree("src/nested/z.py", "src/a.py")
    result = discover_sources(project, ["src"])
    assert result == tuple(sorted(files))


def test_discover_sources_deduplicates_overlapping_selections(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    project, files, _ = write_test_tree("src/one.py")
    result = discover_sources(project, ["src", *files])
    assert result == files


def test_discover_sources_excludes_file_names(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    project, (kept, _), _ = write_test_tree("src/keep.py", "src/skip.py")
    result = discover_sources(project, [project / "src"], exclude_files=["skip.py"])
    assert result == (kept,)


def test_discover_sources_accepts_empty_directory(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    project, _, dirs = write_test_tree(directories=("empty",))
    result = discover_sources(project, dirs)
    assert result == ()


def test_discover_sources_skips_non_python_files_in_directories(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    project, (module, _), _ = write_test_tree("src/module.py", "src/readme.txt")
    result = discover_sources(project, [project / "src"])
    assert result == (module,)


def test_discover_sources_traverses_multiple_roots_by_default(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    project, files, _ = write_test_tree("src_a/a.py", "src_b/b.py")
    result = discover_sources(
        project,
        source_roots=[project / "src_a", project / "src_b"],
    )
    assert result == files


def test_discover_sources_deduplicates_overlapping_roots(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    project, files, _ = write_test_tree("src/nested/module.py")
    parent = project / "src"
    child = parent / "nested"

    result = discover_sources(project, source_roots=[parent, child])
    assert result == files


def test_discover_sources_rejects_selection_outside_source_roots(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    project, files, _ = write_test_tree("other.py", directories=("src",))
    with pytest.raises(SourceDiscoveryError, match="outside configured source roots"):
        discover_sources(project, files, source_roots=[project / "src"])


def test_discover_sources_rejects_internal_symlink_outside_source_roots(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    project, (target,), (source_root,) = write_test_tree(
        "other/module.py",
        directories=("src",),
    )
    (source_root / "linked.py").symlink_to(target)

    with pytest.raises(SourceDiscoveryError, match="outside configured source roots"):
        discover_sources(project, source_roots=[source_root])


@pytest.mark.parametrize("selection", ["missing.py", "missing"])
def test_discover_sources_rejects_missing_path(
    write_test_tree: WriteTestTree[TreePaths],
    selection: str,
) -> None:
    project = write_test_tree().root
    with pytest.raises(SourceDiscoveryError, match="Could not resolve source path"):
        discover_sources(project, [selection])


def test_discover_sources_rejects_non_python_file(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    project, files, _ = write_test_tree("data.txt")
    with pytest.raises(SourceDiscoveryError, match="Unsupported source file extension"):
        discover_sources(project, files)


def test_discover_sources_rejects_root_escape(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    project, files, _ = write_test_tree("../outside.py")
    with pytest.raises(SourceDiscoveryError, match="outside the project root"):
        discover_sources(project, files)


def test_discover_sources_rejects_symlink_escape(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    project, (outside,), _ = write_test_tree("../outside.py")
    linked = project / "linked.py"
    linked.symlink_to(outside)

    with pytest.raises(SourceDiscoveryError, match="outside the project root"):
        discover_sources(project, [linked])


def test_discover_sources_rejects_nested_directory_symlink_escape(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    project, (module,), (source_root,) = write_test_tree(
        "../outside/module.py",
        directories=("src",),
    )
    outside = module.parent
    (source_root / "linked").symlink_to(outside, target_is_directory=True)

    with pytest.raises(SourceDiscoveryError, match="outside the project root"):
        discover_sources(project, source_roots=[source_root])


def test_discover_sources_rejects_invalid_source_root(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    project = write_test_tree().root
    with pytest.raises(SourceDiscoveryError, match="Could not resolve source path"):
        discover_sources(project, source_roots=["missing"])


def test_discover_sources_rejects_file_as_source_root(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    project, files, _ = write_test_tree("module.py")
    with pytest.raises(SourceDiscoveryError, match="not a directory"):
        discover_sources(project, source_roots=files)


def test_discover_sources_reports_directory_read_error(
    write_test_tree: WriteTestTree[TreePaths],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project, _, (source,) = write_test_tree(directories=("src",))
    original_iterdir = Path.iterdir

    def fail_on_source_directory(path: Path) -> Iterator[Path]:
        if path == source:
            msg = "access denied"
            raise PermissionError(msg)
        return original_iterdir(path)

    monkeypatch.setattr(Path, "iterdir", fail_on_source_directory)

    with pytest.raises(SourceDiscoveryError, match="Could not read source directory"):
        discover_sources(project, [source])


def test_discover_sources_reports_broken_symlink_during_traversal(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    project, _, (source,) = write_test_tree(directories=("src",))
    (source / "broken.py").symlink_to(project / "missing.py")

    with pytest.raises(SourceDiscoveryError, match="Could not resolve source path"):
        discover_sources(project, [source])


def test_discover_sources_rejects_non_file_python_selection(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    project = write_test_tree().root
    source = project / "module.py"
    os.mkfifo(source)

    with pytest.raises(SourceDiscoveryError, match="is not a file"):
        discover_sources(project, [source])
