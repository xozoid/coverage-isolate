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
from coverage_isolate.plugin_.state import SOURCE_TESTS_KEY

if TYPE_CHECKING:
    from coverage_isolate.config.types import CoverageIsolateConfig


def finish_collection(session: pytest.Session) -> None:
    """Resolve and store source mappings after pytest collection.

    Raises:
        pytest.UsageError: If configured source paths cannot be mapped to tests.
    """
    if not session.config.getoption("iso"):
        return
    try:
        expanded = _resolve_source_tests(
            session.config,
            tuple(item.path for item in session.items),
        )
    except (
        exc.ConfigurationError,
        exc.SourceDiscoveryError,
        exc.MappingError,
    ) as error:
        raise pytest.UsageError(str(error)) from error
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
    selections = cast("list[str]", config.getoption("iso_source"))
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
    mappings = map_sources_to_tests(sources, project)
    return {
        source: expand_test_targets(targets, collected_test_files, project.project_root)
        for source, targets in mappings.items()
    }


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
