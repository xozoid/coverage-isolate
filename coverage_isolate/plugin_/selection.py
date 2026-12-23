"""Resolve source mappings for pytest collection."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
from coverage.files import GlobMatcher

import coverage_isolate.exceptions as exc
from coverage_isolate.config import load_config
from coverage_isolate.discovery import discover_sources
from coverage_isolate.mapping import expand_test_targets, map_sources_to_tests
from coverage_isolate.plugin_.state import (
    POSITIONAL_SOURCES_KEY,
    SOURCE_TESTS_KEY,
    TEST_SELECTION_KEY,
)

if TYPE_CHECKING:
    from coverage_isolate.config.types import CoverageIsolateConfig


def select_source_arguments(config: pytest.Config, args: list[str]) -> None:
    """Replace positional source paths with their mapped pytest targets.

    Raises:
        pytest.UsageError: If selected source paths cannot be mapped.
    """
    candidates = cast(
        "list[str]",
        getattr(config.known_args_namespace, "file_or_dir", []),
    )
    if not candidates:
        return
    try:
        project = load_config(config.rootpath)
        selected = _source_arguments(config, project)
        mappings = (
            _selected_mappings(_normalize_module_sources(project), selected)
            if selected
            else {}
        )
    except (
        exc.ConfigurationError,
        exc.SourceDiscoveryError,
        exc.MappingError,
    ) as error:
        raise pytest.UsageError(str(error)) from error
    if not selected:
        config.stash[TEST_SELECTION_KEY] = True
        return
    config.stash[POSITIONAL_SOURCES_KEY] = frozenset(mappings)
    if len(candidates) > len(selected):
        config.stash[TEST_SELECTION_KEY] = True
    all_targets = {target for paths in mappings.values() for target in paths}
    targets = [
        target
        for target in sorted(all_targets)
        if not any(
            target != other and other.is_dir() and target.is_relative_to(other)
            for other in all_targets
        )
    ]
    for argument, _ in selected:
        index = len(args) - 1 - args[::-1].index(argument)
        del args[index]
    args[0:0] = [f"--iso-source={source}" for source in mappings]
    separator = args.index("--") if "--" in args else len(args)
    args[separator:separator] = [str(target) for target in targets]


def _source_arguments(
    config: pytest.Config,
    project: CoverageIsolateConfig,
) -> list[tuple[str, Path]]:
    """Find positional arguments that refer to configured source paths.

    Returns:
        Arguments paired with their resolved source paths.
    """
    roots = tuple(
        _source_path(project.project_root, source) for source in project.source or ()
    )
    roots += (*project.test_roots, *project.test_paths)
    test_roots = (*project.test_roots.values(), project.project_root / "tests")
    test_roots += tuple(
        target for targets in project.test_paths.values() for target in targets
    )
    candidates = cast("list[str]", config.known_args_namespace.file_or_dir)
    selected: list[tuple[str, Path]] = []
    for argument in candidates:
        if "::" in argument:
            continue
        path = (config.invocation_params.dir / argument).resolve()
        if not path.exists() or not any(path.is_relative_to(root) for root in roots):
            continue
        if any(path.is_relative_to(root) for root in test_roots):
            continue
        if path.name.startswith("test_") or path.name.endswith("_test.py"):
            continue
        selected.append((argument, path))
    return selected


def _selected_mappings(
    project: CoverageIsolateConfig,
    selected: list[tuple[str, Path]],
) -> dict[Path, tuple[Path, ...]]:
    """Map selected source paths to test targets.

    Returns:
        The source files and corresponding test targets.

    Raises:
        SourceDiscoveryError: If no source files are selected.
    """
    sources = discover_sources(
        project.project_root,
        (path for _, path in selected),
        exclude_files=("__init__.py",),
    )
    mappings = map_sources_to_tests(_filter_omitted(sources, project), project)
    if not mappings:
        msg = "No source files found in selected paths"
        raise exc.SourceDiscoveryError(msg)
    return mappings


def finish_collection(session: pytest.Session) -> None:
    """Resolve and store source mappings after pytest collection.

    Raises:
        pytest.UsageError: If configured source paths cannot be mapped to tests.
    """
    if not session.config.getoption("iso"):
        return
    collected = tuple(item.path for item in session.items)
    try:
        expanded = _resolve_source_tests(
            session.config,
            collected,
        )
    except (
        exc.ConfigurationError,
        exc.SourceDiscoveryError,
        exc.MappingError,
    ) as error:
        raise pytest.UsageError(str(error)) from error
    if session.config.stash.get(TEST_SELECTION_KEY, False):
        selected_files = set(collected)
        source_selections = session.config.stash.get(
            POSITIONAL_SOURCES_KEY,
            frozenset[Path](),
        )
        expanded = {
            source: (
                targets
                if source in source_selections
                else tuple(target for target in targets if target in selected_files)
            )
            for source, targets in expanded.items()
            if source in source_selections or selected_files.intersection(targets)
        }
        if not expanded and collected:
            msg = "--iso found no source mappings for the selected tests"
            raise pytest.UsageError(msg)
    session.config.stash[SOURCE_TESTS_KEY] = expanded
    session.config.option.cov_fail_under = 0


def _resolve_source_tests(
    config: pytest.Config,
    collected_test_files: tuple[Path, ...],
) -> dict[Path, tuple[Path, ...]]:
    """Map discovered source files to collected test files.

    Returns:
        Mappings for configured source files.

    Raises:
        pytest.UsageError: If source selections resolve to no Python files.
        SourceDiscoveryError: If a coverage module cannot be resolved to a file.
    """
    project = load_config(config.rootpath)
    selections = _report_selections(config)
    if not selections and not project.source:
        msg = (
            "--iso requires coverage run:source in project configuration or at "
            "least one --iso-source PATH"
        )
        raise exc.SourceDiscoveryError(msg)
    directory_sources = tuple(
        source
        for source in project.source or ()
        if (project.project_root / source).is_dir()
    )
    source_roots = tuple(project.project_root / source for source in directory_sources)
    module_selections: list[Path] = []
    if not selections:
        for source in project.source or ():
            candidate = project.project_root / source
            if candidate.is_dir():
                continue
            module_file = candidate.with_suffix(".py")
            if not module_file.is_file():
                module_path = Path(*source.split(".")).with_suffix(".py")
                module_file = project.project_root / module_path
            if not module_file.is_file():
                msg = (
                    f"Coverage source {source!r} is not a source directory or a "
                    "resolvable Python module; configure a filesystem source root "
                    "or pass --iso-source PATH"
                )
                raise exc.SourceDiscoveryError(msg)
            module_selections.append(module_file)
        if module_selections:
            module_roots = tuple(path.parent for path in module_selections)
            source_roots = (*source_roots, *module_roots)
            module_source_roots = tuple(
                path.relative_to(project.project_root).as_posix() or "."
                for path in module_roots
            )
            project = replace(
                project,
                source=(*directory_sources, *module_source_roots),
            )
    discovery_selections = (*selections, *module_selections)
    if not selections and module_selections:
        discovery_selections += tuple(
            project.project_root / source for source in directory_sources
        )
    excluded_files = ("__init__.py",) if not selections else ()
    sources = discover_sources(
        project.project_root,
        discovery_selections,
        source_roots=source_roots,
        exclude_files=excluded_files,
    )
    sources = _filter_omitted(sources, project)
    if not sources:
        msg = (
            "--iso found no source files; configure coverage run:source or "
            "provide --iso-source PATH"
        )
        raise pytest.UsageError(msg)
    mappings = _map_selected_sources(sources, project, config)
    return {
        source: expand_test_targets(targets, collected_test_files, project.project_root)
        for source, targets in mappings.items()
    }


def _map_selected_sources(
    sources: tuple[Path, ...],
    project: CoverageIsolateConfig,
    config: pytest.Config,
) -> dict[Path, tuple[Path, ...]]:
    """Map sources while ignoring unrelated conventional mapping failures.

    Returns:
        The source-to-test mappings.

    Raises:
        MappingError: If an explicitly selected source has an invalid mapping.
    """
    mapping_project = _normalize_module_sources(project)
    if not config.stash.get(TEST_SELECTION_KEY, False):
        return map_sources_to_tests(sources, mapping_project)
    positional = config.stash.get(POSITIONAL_SOURCES_KEY, frozenset[Path]())
    mappings: dict[Path, tuple[Path, ...]] = {}
    for source in sources:
        try:
            mappings.update(map_sources_to_tests((source,), mapping_project))
        except exc.MappingError:
            if source in positional:
                raise
    return mappings


def _report_selections(config: pytest.Config) -> list[str]:
    """Use all configured sources when positional source and test paths are mixed.

    Returns:
        Explicit report paths, or an empty list to discover configured sources.
    """
    if config.stash.get(POSITIONAL_SOURCES_KEY, frozenset[Path]()) and config.stash.get(
        TEST_SELECTION_KEY,
        False,
    ):
        return []
    return cast("list[str]", config.getoption("iso_source"))


def _normalize_module_sources(project: CoverageIsolateConfig) -> CoverageIsolateConfig:
    """Use a module's containing directory as its mapping root.

    Returns:
        The project with module names replaced by their containing directories.
    """
    sources: list[str] = []
    for source in project.source or ():
        candidate = _source_path(project.project_root, source)
        if candidate.is_file():
            sources.append(
                candidate.parent.relative_to(project.project_root).as_posix(),
            )
        else:
            sources.append(source)
    if project.source is None:
        return project
    return replace(project, source=tuple(sources))


def _source_path(root: Path, source: str) -> Path:
    """Resolve a configured module name or directory within the project.

    Returns:
        Its filesystem path, or the original path if it cannot be resolved.
    """
    candidate = root / source
    if candidate.exists():
        return candidate
    module = root / Path(*source.split(".")).with_suffix(".py")
    return module if module.is_file() else candidate


def _filter_omitted(
    sources: tuple[Path, ...],
    project: CoverageIsolateConfig,
) -> tuple[Path, ...]:
    """Apply coverage.py's run and report omission patterns to sources.

    Returns:
        Sources not excluded by either setting.
    """
    patterns = (*project.run_omit, *(project.report_omit or ()))
    matcher = GlobMatcher(
        pattern
        for omit in patterns
        for pattern in (omit, str(project.project_root / omit))
    )
    return tuple(source for source in sources if not matcher.match(str(source)))
