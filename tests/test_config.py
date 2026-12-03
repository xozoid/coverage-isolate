from __future__ import annotations

import re
from typing import TYPE_CHECKING, cast

import pytest

import coverage_isolate.exceptions as exc
from coverage_isolate.config import load_config
from coverage_isolate.config.parsing import parse_config

if TYPE_CHECKING:
    from pathlib import Path

    from tests.helpers import TreePaths, WriteTestTree


@pytest.fixture
def project(
    write_test_tree: WriteTestTree[TreePaths],
    request: pytest.FixtureRequest,
) -> Path:
    """Create a project with the parametrized configuration.

    Returns:
        The temporary project directory.
    """
    contents = cast("str", request.param)
    return write_test_tree(("pyproject.toml", contents)).root


def test_load_config_reads_coverage_absent_options(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    project, _, _ = write_test_tree(
        (
            "pyproject.toml",
            """\
[project]
name = 'fixture'
""",
        ),
    )
    config = load_config(project)

    assert config.project_root == project
    assert config.source is None
    assert config.run_omit == ()
    assert config.report_omit is None
    assert config.test_roots == {}
    assert config.test_paths == {}


def test_load_config_reads_coverage_source_and_omit_patterns(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    project, (_, source_path, test_path), _ = write_test_tree(
        (
            "pyproject.toml",
            """\
[tool.coverage.run]
source = ["src", "pkg.module"]
omit = ["*/generated/*", "*/legacy.py"]

[tool.coverage.report]
omit = ["*/tests/*"]

[tool.coverage-isolate.test-roots]
"pkg.module" = "tests"

[tool.coverage-isolate.test-paths]
"src/api.py" = ["tests/test_api.py"]
""",
        ),
        "src/api.py",
        "tests/test_api.py",
        directories=("pkg.module",),
    )

    config = load_config(project)

    assert config.source == ("src", "pkg.module")
    assert config.run_omit == ("*/generated/*", "*/legacy.py")
    assert config.report_omit == ("*/tests/*",)
    assert config.test_roots == {project / "pkg.module": project / "tests"}
    expected_paths = {source_path: (test_path,)}
    assert config.test_paths == expected_paths


def test_load_config_allows_parent_components_that_stay_within_project(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    project, _, _ = write_test_tree(
        (
            "pyproject.toml",
            """\
[tool.coverage-isolate.test-roots]
"src/../tests" = "tests"
""",
        ),
        directories=("src", "tests"),
    )
    config = load_config(project)
    assert config.test_roots == {project / "tests": project / "tests"}


def test_load_config_rejects_symlink_escape(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    project, (_, _, outside), _ = write_test_tree(
        (
            "pyproject.toml",
            """\
[tool.coverage-isolate.test-paths]
"src/mod.py" = "linked/test.py"
""",
        ),
        "src/mod.py",
        "../outside/test.py",
    )
    (project / "linked").symlink_to(outside.parent, target_is_directory=True)

    with pytest.raises(
        exc.SourceDiscoveryError,
        match=r"resolves outside the project root",
    ):
        load_config(project)


@pytest.mark.parametrize(
    "project",
    [
        """\
[tool.coverage-isolate]
source-roots = ["src"]
""",
        """\
[tool.coverage-isolate]
test-root = "tests"
""",
        """\
[tool.coverage-isolate]
exclude-files = ["generated.py"]
""",
        """\
[tool.coverage-isolate]
unknown = true
""",
    ],
    indirect=True,
)
def test_load_config_rejects_invalid_settings(project: Path) -> None:
    message = "Unknown [tool.coverage-isolate] setting"
    with pytest.raises(exc.ConfigurationError, match=re.escape(message)):
        load_config(project)


@pytest.mark.parametrize(
    "project",
    [
        """\
[tool.coverage-isolate.test-paths]
"../outside/source.py" = "tests/test.py"
""",
    ],
    indirect=True,
)
def test_load_config_rejects_source_path_outside_project(
    project: Path,
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    write_test_tree("../outside/source.py")

    with pytest.raises(
        exc.SourceDiscoveryError,
        match="outside the project root",
    ):
        load_config(project)


def test_load_config_reports_missing_pyproject(tmp_path: Path) -> None:
    with pytest.raises(
        exc.ConfigurationError,
        match="Project configuration not found",
    ):
        load_config(tmp_path)


@pytest.mark.parametrize(
    ("project", "message", "error"),
    [
        (
            """\
[tool.coverage-isolate]
test-roots = 1
""",
            r"test-roots must be a table of paths",
            exc.ConfigurationError,
        ),
        (
            """\
[tool.coverage-isolate.test-roots]
"../outside/src" = "tests"
""",
            r"outside the project root",
            exc.SourceDiscoveryError,
        ),
        (
            """\
[tool.coverage-isolate.test-roots]
"src" = "../outside/tests"
""",
            r"outside the project root",
            exc.SourceDiscoveryError,
        ),
        (
            """\
[tool.coverage-isolate.test-paths]
"src/mod.py" = []
""",
            r"test-paths mapping for .*mod\.py cannot be empty",
            exc.ConfigurationError,
        ),
        (
            """\
[tool.coverage-isolate.test-paths]
"src/mod.py" = ["tests/test.py", "tests/test.py"]
""",
            r"test-paths mapping for .*mod\.py contains duplicates",
            exc.ConfigurationError,
        ),
        (
            """\
[tool.coverage-isolate.test-paths]
"src/mod.py" = 1
""",
            r"test-paths must be a non-empty string",
            exc.ConfigurationError,
        ),
    ],
    indirect=["project"],
)
def test_load_config_rejects_invalid_values(
    project: Path,
    message: str,
    error: type[Exception],
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    write_test_tree(
        "src/mod.py",
        "tests/test.py",
        directories=("../outside/src", "../outside/tests"),
    )

    with pytest.raises(error, match=message):
        load_config(project)


@pytest.mark.parametrize(
    "project",
    [
        """\
[tool.coverage-isolate.test-paths]
"src/mod.py" = "/tests/test.py"
""",
    ],
    indirect=True,
)
def test_load_config_rejects_absolute_test_path_outside_project(
    project: Path,
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    write_test_tree("src/mod.py")
    with pytest.raises(
        exc.SourceDiscoveryError,
        match=r"Could not resolve test-paths path /tests/test\.py",
    ):
        load_config(project)


def test_parse_config_accepts_absolute_mapping_paths_inside_project(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    project, (source, target), _ = write_test_tree("src/mod.py", "tests/test_mod.py")

    config = parse_config(
        project,
        {"tool": {"coverage-isolate": {"test-paths": {str(source): str(target)}}}},
        None,
        [],
        None,
    )

    assert config.test_paths == {source: (target,)}


@pytest.mark.parametrize(
    "project",
    [
        "tool = 'not a table'",
        """\
[tool]
coverage-isolate = 'not a table'
""",
        """\
[tool.coverage-isolate]
test-roots = 'not a table'
""",
        """\
[tool.coverage-isolate]
test-paths = 'not a table'
""",
    ],
    indirect=["project"],
)
def test_load_config_rejects_non_table_values(project: Path) -> None:
    with pytest.raises(exc.ConfigurationError):
        load_config(project)


def test_load_config_reports_invalid_toml(
    write_test_tree: WriteTestTree[TreePaths],
) -> None:
    project, _, _ = write_test_tree(
        ("pyproject.toml", "[tool.coverage-isolate"),
    )
    with pytest.raises(exc.ConfigurationError, match=r"Could not read"):
        load_config(project)


@pytest.mark.parametrize("source", [1, ["src", 1]])
def test_parse_config_rejects_non_string_coverage_source(
    tmp_path: Path,
    source: object,
) -> None:
    with pytest.raises(exc.ConfigurationError, match=r"coverage option run:source"):
        parse_config(tmp_path, {}, source, [], None)


@pytest.mark.parametrize("run_omit", [None, []])
def test_parse_config_accepts_unset_run_omit(tmp_path: Path, run_omit: object) -> None:
    config = parse_config(tmp_path, {}, None, run_omit, None)
    assert config.run_omit == ()


def test_parse_config_rejects_invalid_run_omit(tmp_path: Path) -> None:
    with pytest.raises(exc.ConfigurationError, match=r"coverage option run:omit"):
        parse_config(tmp_path, {}, None, 0, None)


def test_parse_config_rejects_missing_root(tmp_path: Path) -> None:
    root = tmp_path / "missing"
    with pytest.raises(exc.SourceDiscoveryError, match="Could not resolve root path"):
        parse_config(root, {}, None, [], None)
