# Contributing

## Environment and dependencies

Install Git, Python 3.12 or later, `uv`, and Node.js 24 or later with npm. Run
`tools/env.sh` from any directory in the repository to sync the locked Python
dependencies, install `prek` Git hooks, fetch Vale styles, run `npm ci`, and create
`.env` and `.env.leave` if they aren't present. The script installs the Vale release
pinned in `.vale.ini` into `.venv/bin/vale`. Use `tools/env.sh --upgrade` to upgrade
Python dependencies before setup.

Add Python development dependencies to the appropriate group in `pyproject.toml`
(`lint`, `spell`, `test`, `coverage`, `types`, `format`, `prek`, or the aggregate `dev`
group). Pin each development dependency to the exact version resolved in `uv.lock`, then
update and commit `uv.lock`:

```sh
uv add --dev package-name
uv lock
uv lock --check
uv sync --locked --all-groups
uv run --no-sync prek run --all-files sync-with-uv
```

Use `uv add --group <group> package-name` for another dependency group, or edit the
project metadata and run `uv lock` when needed. Set the exact pin to the version
selected by the lockfile. Leave runtime dependencies in `[project.dependencies]`
unpinned. The `dev` group includes all groups for the complete local environment. The
`format` group includes `prek` for its text file sorting hook; CI selects only the
groups each independent job needs. Update npm development dependencies with
`npm install --save-dev package-name` and commit both `package.json` and
`package-lock.json`. Dependabot checks npm and GitHub Actions dependencies weekly.
Dependabot security updates run independently when enabled in repository settings.

## Tests and checks

Run tests and coverage from the repository root:

```sh
uv run pytest
uv run pytest --cov -p no:coverage-isolate
```

The coverage report enforces the configured 100% minimum. `tools/linters.sh` runs Ruff,
`basedpyright`, `codespell`, and Vale (errors only). The spelling and prose checks
respect Git ignore rules. The lint script syncs Vale styles and needs network access.
`tools/formatters.sh` runs Ruff format, Prettier, `Taplo`, and sorts `.txt` files. These
scripts apply formatting changes; review the resulting diff.

The xdist integration tests run in a separate CI job with `pytest-xdist==3.9.0`. To run
them locally, install that version into the project environment with
`uv pip install --python .venv/bin/python pytest-xdist==3.9.0`, then run
`uv run --no-sync pytest tests/plugin/test_xdist.py`. pytest-xdist is optional for users
and isn't enabled automatically.

`uv run prek run --all-files` runs the configured hooks against all files. The hooks
include Ruff lint and format, `codespell`, `Taplo`, `basedpyright`, `.txt` sorting,
standard file checks, Vale, and Prettier. `tools/env.sh` installs the Git hooks so
`prek` runs on commits. The `sync-with-uv` hook keeps hook revisions aligned with Python
packages in `uv.lock`; run it after changing hook revisions or relevant dependencies,
then review and commit the lockfile changes.

Test fixtures under `tests/data/` are excluded from linting, formatting, and hooks so
they can contain invalid or unformatted input.

Run `python tools/update_dependencies.py` to update the Vale release pin and
exact-pinned Python dependencies in the project and dependency groups. The script
resolves the pins together, updates `uv.lock`, formats the manifest, and synchronizes
hook revisions. Review the changes; the script doesn't update npm packages or GitHub
Actions.

The weekly **Update dependencies** workflow runs the script and opens or updates a pull
request when it finds changes. It can also be started manually. Enable **Allow GitHub
Actions to create and approve pull requests** in repository workflow settings, and
approve the pull request's workflow runs to start CI. CI checks that `sync-with-uv`
leaves tracked files unchanged on every pull request.

## Agent instructions and skills

Persistent repository guidance lives in the root `AGENTS.md`. Focused, task-specific
Agent Skills live under `.agents/skills/`; each skill has a `SKILL.md` with metadata
that helps compatible agents discover when to use it. `AGENTS.md` describes project-wide
expectations, while skills provide checklists for particular tasks. Contributors can
extend or maintain skills by adding a narrowly scoped directory and a valid `SKILL.md`,
then updating its instructions when project workflows change. See the
[Agent Skills specification](https://agentskills.io/specification) for the format.

Fixture and test selection guidance lives in `.agents/skills/testing/SKILL.md`.

This project records the full upstream template commit used during adoption in
`.agents/skills/update-from-template/HISTORY.md`. For later updates, compare and migrate
template changes while preserving project-specific customizations, run the relevant
checks above, and update that history file only after the migration succeeds. It also
keeps the persistent record of intentionally skipped changes; the skill instructions
remain unchanged.

## Pull requests and CI

Open a pull request against `main`. CI keeps checks in separate jobs: pytest on Python
3.12 through 3.15, pytest against the lowest compatible runtime dependencies on Python
3.12 including minimum pytest, Ruff, `basedpyright`, formatting (Ruff, Prettier,
`Taplo`, text file sorting), spelling, Vale, coverage, wheel installation and import
validation on each supported Python version, and `sync-with-uv`. Run the relevant local
commands and ensure CI passes. Update tests and documentation when behavior or
contributor instructions change.

## Releases

`hatch-vcs` reads the package version from Git tags. Create and publish a GitHub Release
with a version tag such as `1.2.3` or `v1.2.3`; the optional `v` is removed for
comparison with the package version. The published-release event starts
`.github/workflows/publish.yml`. It runs CI first, builds the distribution, verifies
that the release tag matches the built version, then publishes to PyPI through trusted
publishing.

Before releasing, ensure the tag resolves to the intended source commit, the matching
PyPI project exists, and trusted publishing is configured for this repository's `pypi`
GitHub environment. A tag that doesn't match the package version fails validation and
isn't published.
