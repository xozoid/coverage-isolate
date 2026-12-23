"""Select per-file coverage and collection-time module execution."""

from __future__ import annotations

import ast
import contextlib
import copy
import re
import tokenize
from pathlib import Path
from typing import TYPE_CHECKING

import coverage

from coverage_isolate.plugin_.state import COLLECTION_CONTEXT

if TYPE_CHECKING:
    from collections.abc import Generator, Sequence


@contextlib.contextmanager
def selected_coverage(
    cov: coverage.Coverage,
    data_file: Path,
) -> Generator[coverage.Coverage, None, None]:
    """Create an isolated coverage dataset with the original reporting settings.

    Yields:
        A coverage instance backed by a temporary dataset.
    """
    selected = coverage.Coverage(data_file=str(data_file), config_file=False)
    selected.config = copy.deepcopy(cov.config)
    selected.config.data_file = str(data_file)
    selected.set_option("report:contexts", None)
    yield selected


def copy_source_data(
    cov: coverage.Coverage,
    selected: coverage.Coverage,
    source: Path,
    contexts: Sequence[str],
    *,
    include_collection: bool,
) -> None:
    """Copy selected test coverage and eligible collection lines for one source."""
    data = cov.get_data()
    target = selected.get_data()
    names = {Path(name).resolve(): name for name in data.measured_files()}
    filename = names.get(source.resolve(), str(source))
    try:
        data.set_query_contexts(list(contexts) or ["(?!)"])
        if data.has_arcs():
            arcs = set(data.arcs(filename) or ())
            if include_collection:
                collection_lines = _collection_lines(cov, source, filename)
                sentinel = -max(1, len(source.read_bytes().splitlines()) + 1)
                arcs.update((sentinel, line) for line in collection_lines)
            target.add_arcs({filename: arcs})
        else:
            lines = set(data.lines(filename) or ())
            if include_collection:
                lines.update(_collection_lines(cov, source, filename))
            target.add_lines({filename: lines})
    finally:
        data.set_query_contexts(None)


def _collection_lines(cov: coverage.Coverage, source: Path, filename: str) -> set[int]:
    """Return executed module-scope lines, excluding function and class bodies.

    Returns:
        Executed collection lines belonging to module scope.
    """
    static = cov.get_option("run:context")
    context = f"{static}|{COLLECTION_CONTEXT}" if static else COLLECTION_CONTEXT
    data = cov.get_data()
    data.set_query_contexts([f"^{re.escape(context)}$"])
    executed = set(data.lines(filename) or ())
    with tokenize.open(source) as stream:
        tree = ast.parse(stream.read(), filename=str(source))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            for statement in node.body:
                executed.difference_update(
                    range(
                        statement.lineno,
                        (statement.end_lineno or statement.lineno) + 1,
                    ),
                )
    return executed
