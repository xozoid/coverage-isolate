from __future__ import annotations

import pytest

from tools import update_dependencies


def test_collect_pins_finds_exact_dependencies_only() -> None:
    text = """\
[project]
dependencies = ["Example_Pkg==1.0", "loose>=2", "wild==3.*"]

[dependency-groups]
dev = ["dev-tool[extra]==4.5; python_version >= '3.12'"]
"""

    pins, names = update_dependencies.collect_pins(text)

    assert pins == {
        "Example_Pkg==1.0": "Example_Pkg>=1.0",
        "dev-tool[extra]==4.5; python_version >= '3.12'": (
            "dev-tool[extra]>=4.5; python_version >= '3.12'"
        ),
    }
    assert names == {
        "Example_Pkg==1.0": "example-pkg",
        "dev-tool[extra]==4.5; python_version >= '3.12'": "dev-tool",
    }


def test_update_pins_changes_only_matching_requirement() -> None:
    text = """\
[project]
dependencies = ["pkg==1.0", "other>=2"]
"""

    updated = update_dependencies.update_pins(text, {"pkg==1.0": "pkg==2.0"})

    assert (
        updated
        == """\
[project]
dependencies = ["pkg==2.0", "other>=2"]
"""
    )


def test_update_pins_rejects_unrelated_toml_changes() -> None:
    text = """\
[project]
dependencies = ["pkg==1.0"]
"""

    with pytest.raises(ValueError, match="Cannot safely rewrite"):
        update_dependencies.update_pins(text, {"missing==1.0": "missing==2.0"})


def test_resolved_pins_uses_locked_version() -> None:
    result = update_dependencies.resolved_pins(
        [{"name": "pkg", "version": "2.3.4"}],
        {"pkg==1.0": "pkg>=1.0"},
        {"pkg==1.0": "pkg"},
    )

    assert result == {"pkg>=1.0": "pkg==2.3.4"}


@pytest.mark.parametrize(
    "packages",
    [[], [{"name": "pkg", "version": "1"}, {"name": "pkg", "version": "2"}]],
)
def test_resolved_pins_requires_single_locked_version(
    packages: list[dict[str, str]],
) -> None:
    with pytest.raises(ValueError, match="Expected one locked version"):
        update_dependencies.resolved_pins(
            packages,
            {"pkg==1": "pkg>=1"},
            {"pkg==1": "pkg"},
        )
