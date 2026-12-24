from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from coverage_isolate.config.types import CoverageIsolateConfig
from coverage_isolate.exceptions import MappingError
from coverage_isolate.mapping import expand_test_targets, map_sources_to_tests

if TYPE_CHECKING:
    from tests.helpers import TreePaths, WriteTestTree


def _config(
    root: Path,
    *,
    roots: dict[Path, Path] | None = None,
    paths: dict[Path, tuple[Path, ...]] | None = None,
    source: tuple[str, ...] | None = None,
) -> CoverageIsolateConfig:
    return CoverageIsolateConfig(
        project_root=root,
        source=source,
        run_omit=(),
        report_omit=None,
        test_roots=roots or {},
        test_paths=paths or {},
    )


def test_explicit_targets_override_convention_and_support_multiple(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    root, (source, conventional, first, second), _ = write_test_tree(
        "pkg/api.py",
        "tests/test_api.py",
        "tests/custom_api.py",
        "tests/integration_api.py",
    )
    config = _config(root, paths={source: (first, second)})

    assert map_sources_to_tests([source], config) == {source: (first, second)}
    assert conventional.exists()


def test_uses_most_specific_configured_source_root(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    root, (source, nested_test, _), _ = write_test_tree(
        "pkg/nested/feature.py",
        "tests/test_feature.py",
        "tests/pkg/nested/test_feature.py",
    )
    config = _config(
        root,
        roots={
            root / "pkg": root / "tests/pkg",
            root / "pkg/nested": root / "tests",
        },
    )

    assert map_sources_to_tests([source], config)[source] == (nested_test,)


def test_conventional_mapping_tries_file_then_directory_candidates(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    root, (source,), dirs = write_test_tree(
        "pkg/_impl/codec.py",
        directories=("tests/_impl/codec",),
    )
    config = _config(root, source=("pkg",))

    assert map_sources_to_tests([source], config)[source] == dirs


@pytest.mark.parametrize("name", ["_enum", "__enum"])
def test_conventional_mapping_strips_leading_underscores(
    write_test_tree: WriteTestTree[TreePaths],
    name: str,
) -> None:
    root, (source, target), _ = write_test_tree(
        f"pkg/{name}.py",
        "tests/test_enum.py",
    )

    assert map_sources_to_tests([source], _config(root, source=("pkg",))) == {
        source: (target,),
    }


def test_conventional_mapping_prefers_literal_name(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    root, (source, literal, _), _ = write_test_tree(
        "pkg/_enum.py",
        "tests/test__enum.py",
        "tests/test_enum.py",
    )

    assert map_sources_to_tests([source], _config(root, source=("pkg",))) == {
        source: (literal,),
    }


def test_conventional_mapping_strips_underscores_for_test_directory(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    root, (source,), (target,) = write_test_tree(
        "pkg/_enum.py",
        directories=("tests/enum",),
    )

    assert map_sources_to_tests([source], _config(root, source=("pkg",))) == {
        source: (target,),
    }


def test_conventional_mapping_preserves_all_underscore_stem(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    root, (source, target), _ = write_test_tree("pkg/_.py", "tests/test__.py")

    assert map_sources_to_tests([source], _config(root, source=("pkg",))) == {
        source: (target,),
    }


@pytest.mark.parametrize("sibling", ["enum.py", "__enum.py"])
def test_conventional_mapping_does_not_strip_ambiguous_names(
    write_test_tree: WriteTestTree[TreePaths],
    sibling: str,
) -> None:
    root, (source, _, _), _ = write_test_tree(
        "pkg/_enum.py",
        f"pkg/{sibling}",
        "tests/test_enum.py",
    )

    with pytest.raises(MappingError, match="No test target found"):
        map_sources_to_tests([source], _config(root, source=("pkg",)))


def test_does_not_fall_back_to_entire_test_root(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    root, files, _ = write_test_tree("pkg/api.py", directories=("tests",))
    config = _config(root, source=("pkg",))

    with pytest.raises(MappingError, match="No test target found") as error:
        map_sources_to_tests(files, config)
    assert f"{root}/tests, " not in str(error.value)


def test_source_directory_maps_to_nested_test_directory(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    root, (source,), dirs = write_test_tree(
        "pkg/_impl/codec.py",
        directories=("tests/_impl",),
    )
    config = _config(root, source=("pkg",))

    assert map_sources_to_tests([source], config)[source] == dirs


def test_selected_source_root_maps_directly_to_test_root(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    root, (), (source_root, test_root) = write_test_tree(directories=("src", "tests"))
    config = _config(root, source=("src",))

    assert map_sources_to_tests([source_root], config) == {
        source_root: (test_root,),
    }


def test_selected_nested_directory_maps_to_matching_test_directory(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    root, (), (source_directory, test_directory) = write_test_tree(
        directories=("src/package/features", "tests/package/features"),
    )
    config = _config(
        root,
        roots={
            root / "src": root / "tests",
        },
    )

    assert map_sources_to_tests([source_directory], config)[source_directory] == (
        test_directory,
    )


def test_expand_directory_targets_to_collected_test_files(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    root, (selected, nested, unrelated, uncollected), _ = write_test_tree(
        "tests/unit/test_one.py",
        "tests/unit/nested/test_two.py",
        "tests/other/test_three.py",
        "tests/unit/helper.py",
    )

    result = expand_test_targets(
        [root / "tests/unit"],
        [selected, nested, unrelated],
        root,
    )

    assert result == tuple(sorted((selected, nested)))
    assert uncollected not in result


def test_expand_targets_deduplicates_files_and_directories(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    root, (test_file,), _ = write_test_tree("tests/test_api.py")

    assert expand_test_targets(
        [root / "tests", test_file],
        [test_file],
        root,
    ) == (test_file,)


def test_expand_targets_preserves_uncollected_file(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    root, (target,), _ = write_test_tree("tests/test_api.py")

    assert expand_test_targets([target], [], root) == (target,)


def test_expand_targets_rejects_collected_file_outside_project(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    project, files, _ = write_test_tree("../test_outside.py")
    with pytest.raises(MappingError, match="outside the project root"):
        expand_test_targets([], files, project)


def test_expand_targets_rejects_collected_directory(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    root, (), dirs = write_test_tree(directories=("tests",))
    with pytest.raises(MappingError, match="Collected Test path is not a file"):
        expand_test_targets([], dirs, root)


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(None, id="not-configured"),
        pytest.param(("other",), id="unmatched"),
    ],
)
def test_reports_missing_source_root_and_configuration(
    write_test_tree: WriteTestTree[TreePaths],
    source: tuple[str, ...] | None,
) -> None:
    root, files, _ = write_test_tree("package/api.py")

    with pytest.raises(MappingError, match="No source root configured") as error:
        map_sources_to_tests(files, _config(root, source=source))

    assert "coverage run:source" in str(error.value)


def test_uses_default_src_root_when_coverage_source_does_not_match(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    root, (source, target), _ = write_test_tree(
        "src/example.py",
        "tests/test_example.py",
    )
    config = _config(root, source=("other",))

    assert map_sources_to_tests([source], config)[source] == (target,)


def test_rejects_unsupported_source_file(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    root, files, _ = write_test_tree("src/data.txt")

    with pytest.raises(MappingError, match="not a Python file"):
        map_sources_to_tests(files, _config(root, source=("src",)))


def test_rejects_special_file_as_test_target(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    root, (source,), (test_dir,) = write_test_tree(
        "src/example.py",
        directories=("tests",),
    )
    target = test_dir / "test_example.py"
    os.mkfifo(target)

    with pytest.raises(MappingError, match="not a file nor directory"):
        map_sources_to_tests([source], _config(root, paths={source: (target,)}))


@pytest.mark.parametrize("invalid", ["missing.py", "outside.py"])
def test_explicit_mapping_rejects_invalid_targets(
    write_test_tree: WriteTestTree[TreePaths],
    invalid: str,
) -> None:
    root, (source,), _ = write_test_tree("pkg/api.py")
    target = (root / invalid) if invalid == "missing.py" else Path("/outside.py")
    config = _config(root, paths={source: (target,)})

    with pytest.raises(MappingError):
        map_sources_to_tests([source], config)


def test_rejects_source_outside_project(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    project, files, _ = write_test_tree("../outside.py")
    with pytest.raises(MappingError, match="outside the project root"):
        map_sources_to_tests(files, _config(project))


def test_conventional_mapping_does_not_mask_unsafe_test_root(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    project, files, _ = write_test_tree("pkg/api.py", directories=("tests",))
    config = _config(
        project,
        roots={project / "pkg": Path("/outside")},
    )

    with pytest.raises(MappingError, match="outside the project root"):
        map_sources_to_tests(files, config)


def test_reports_all_sources_without_test_targets(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    root, (first, mapped, last, target), _ = write_test_tree(
        "src/first.py",
        "src/mapped.py",
        "src/last.py",
        "tests/test_mapped.py",
    )
    config = _config(root, source=("src",))

    with pytest.raises(MappingError) as error:
        map_sources_to_tests((last, mapped, first), config)

    message = str(error.value)
    assert f"No test target found for source {first}" in message
    assert f"No test target found for source {last}" in message
    assert str(root / "tests/test_first.py") in message
    assert str(root / "tests/test_last.py") in message
    assert str(mapped) not in message
    assert str(target) not in message
    assert message.index(str(first)) < message.index(str(last))
