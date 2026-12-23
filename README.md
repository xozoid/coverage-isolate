# coverage-isolate

[![CI][ci-badge]][ci] [![PyPI publishing][pypi-badge]][pypi-url]

## Overview

`coverage-isolate` is a Python package for reporting test coverage for selected source
files. The package implementation is still in progress.

## Configuration

Configure source and test paths in your project's `pyproject.toml`:

```toml
[tool.coverage.run]
source = ["coverage_isolate"]

[tool.coverage-isolate.test-roots]
"coverage_isolate" = "tests"

[tool.coverage-isolate.test-paths]
"coverage_isolate/config.py" = "tests/test_config.py"
```

Source selection and file omissions use Coverage.py's settings, including `run.omit` and
`report.omit`. Explicit test paths may be a single path or an array of paths. Test
mapping will use pytest's `testpaths` by default, falling back to `tests` when it's
unset. The CLI coverage workflows are still in progress.

## Test-file contexts

`pytest --iso` starts pytest-cov and reports each configured source file using coverage
from its mapped test files. Use `--iso-source PATH` to limit the report to a source file
or directory; the option can be repeated. The selected paths limit the report, not the
tests pytest runs. Each row must meet Coverage.py's `fail_under` threshold. Mapped test
files that weren't collected or didn't run a test are reported as unavailable. The
isolated table replaces pytest-cov’s aggregate terminal report; explicitly requested
non-terminal reports remain available. Inspect the recorded contexts with
`coverage json --show-contexts`.

Test setup, calls, and teardown use the current test file's context. A session or module
fixture's finalizer uses the context of the test that triggers its teardown, which may
be a different file from the one that created it. Executed module-scope lines in
successfully imported source files count during collection for every mapped test file.
Function and class bodies executed during collection don't count; neither do
collection-time branch outcomes. When a function body shares a line with its definition,
that line can't be separated and is excluded from collection credit. Tests share normal
pytest process and fixture state.

Isolation can't be combined with `--cov-context`, `--cov-append`, or Coverage.py's
`dynamic_context`. Appended data could make an old context appear to belong to the
current run. Isolation selects the `ctrace` coverage core when no core is configured.
The `sysmon` core is rejected because it can omit contexts for shared lines; use
`COVERAGE_CORE=ctrace pytest --iso` if that core is selected. Test files outside the
pytest root use their resolved absolute paths as contexts. Validation warns about test
files without a recorded context: they may not execute measured code, or their coverage
collection may be incomplete. That can mean either its tests didn't execute code
included by the coverage configuration or coverage collection was incomplete.

For shell completion, install the optional extra with
`pip install 'coverage-isolate[completion]'`. In Bash, enable completion with:

```sh
eval "$(register-python-argcomplete coverage-isolate)"
```

See the [argcomplete documentation](https://kislyuk.github.io/argcomplete/) for other
shells and persistent setup.

## Development setup

Install Git, Python 3.12 or later, [uv](https://docs.astral.sh/uv/), Node.js 24 or later
with npm, and Vale. From the repository root, run:

```sh
tools/env.sh
```

The script synchronizes the locked Python dependencies, installs `prek` Git hooks,
installs Vale if it's missing (using a supported system package manager), downloads Vale
styles, installs npm dependencies with `npm ci`, and creates `.env` and `.env.leave` if
absent. They're for [`autoenv`](https://github.com/hyperupcall/autoenv): `.env`
activates the project virtual environment when you enter the repository, and
`.env.leave` deactivates it when you leave. Existing files stay in place.
`tools/env.sh --upgrade` first upgrades the Python lockfile, then syncs and performs the
same setup.

Common commands:

```sh
uv run pytest
uv run pytest --cov -p no:coverage-isolate
tools/linters.sh
tools/formatters.sh
uv run prek run --all-files
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for dependency updates, checks, and release
steps.

The project records the full upstream template commit used during adoption in
`.agents/skills/update-from-template/HISTORY.md`. Use the `update-from-template` skill
for later template updates; it preserves project-specific changes and updates the
history only after the migration and checks succeed. That file tracks the template
source, applied revision, and intentionally skipped changes.

## Releases

`hatch-vcs` uses setuptools-scm to derive versions from Git tags and history, including
development versions when a commit isn't exactly tagged. The configured `0.1.0` fallback
applies only if version detection fails. Publish a GitHub Release whose tag is a valid
version tag, optionally prefixed with `v` (for example, `v1.2.3`). Publishing the
release starts the publish workflow, which runs the CI workflow, builds the package, and
checks that the tag version matches the built package version. After validation, GitHub
Actions publishes to PyPI using trusted publishing. The workflow expects the
`coverage-isolate` PyPI project and a GitHub environment named `pypi`.

[ci]:
  https://github.com/xozoid/coverage-isolate/actions/workflows/ci.yml?query=branch%3Amain
[ci-badge]:
  https://github.com/xozoid/coverage-isolate/actions/workflows/ci.yml/badge.svg?branch=main
[pypi-badge]: https://img.shields.io/pypi/v/coverage-isolate.svg
[pypi-url]: https://pypi.org/project/coverage-isolate/
