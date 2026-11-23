from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple, Protocol, TypeVar

if TYPE_CHECKING:
    from pathlib import Path


class TreePaths(NamedTuple):
    """Paths created for a temporary project."""

    root: Path
    files: tuple[Path, ...]
    dirs: tuple[Path, ...]


TreeResult_co = TypeVar("TreeResult_co", covariant=True)


class WriteTestTree(Protocol[TreeResult_co]):
    """Create a temporary project tree and return its paths."""

    def __call__(
        self,
        *files: str | tuple[str, str],
        directories: tuple[str, ...] = (),
    ) -> TreeResult_co:
        """Create a project tree from file names and optional contents.

        Returns:
            The project root and created paths.
        """
        ...
