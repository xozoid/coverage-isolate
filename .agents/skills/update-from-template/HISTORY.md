# Template update history

Template-Source: `xozoid/python-template`

Template-Revision: `bd41f51215bb56ea058b3a986ff0c0f0c0ebf15d`

The revision is the full upstream template commit last fully applied to this project. It
is not a commit from the target repository. Adoption sets the initial revision to the
upstream commit used to create the project. During later updates, change this file only
after the applicable migration succeeds and validation passes.

## Skipped template changes

Record each intentional skip with the target template revision where it was first
skipped, affected path or behavior, a short description, and the reason. At each later
update, check whether changes touch or depend on a recorded skip. Review template
evolution from that skip revision through the new target revision; determine whether
later changes build on, replace, or invalidate the skipped change, and reconsider the
local adaptation accordingly. Do not treat a skip as permanent. After a successful
migration, update the entry with its current disposition or remove it if it is resolved
or no longer relevant.

- `e015c65df679ed634b6671fb73ccd85c40c667e8`,
  `.agents/skills/project-initialization/SKILL.md`: Did not add this skill because
  project initialization is complete and that workflow is not applicable here. The later
  initialization changes were reviewed through
  `fbff5300d85a33a12a81e2cad8a48ff6c59fbad4`, including the coverage, isolated-test,
  fixture, integration, and wheel-check checklist changes. The skill remains
  inapplicable after adoption and is still intentionally omitted.

- `70707cf5461cab757f9f3274753c34f67880d4bd`, `tests/conftest.py`: The template adds a
  fixture that copies test data based on test names. This project uses its own test tree
  fixture and existing data layout, so the additional fixture remains unnecessary after
  reviewing the extracted data fixture and new tree writer through
  `bd41f51215bb56ea058b3a986ff0c0f0c0ebf15d`. The existing tree writer has different
  content and directory semantics, and avoids adding an unused parallel fixture.
- `7b94d5fe2b82b012bada2e4c548f928149a04583`, `.github/workflows/ci.yml`,
  `pyproject.toml`, and contributor documentation: The template enables its installed
  coverage-isolate plugin for isolated coverage. This project develops that plugin and
  already tests its behavior extensively; its aggregate coverage run deliberately
  disables the plugin. Later CI changes through
  `fbff5300d85a33a12a81e2cad8a48ff6c59fbad4` preserve this project-specific coverage
  workflow and dependencies.

- `fbff5300d85a33a12a81e2cad8a48ff6c59fbad4`, `tests/fixtures/`, `pyproject.toml`, and
  `uv.lock`: The template's clock and data fixture bundles and `time-machine` dependency
  remain unnecessary for this project's existing fixtures and test layout after review
  through `bd41f51215bb56ea058b3a986ff0c0f0c0ebf15d`.
- `fbff5300d85a33a12a81e2cad8a48ff6c59fbad4`, `pyproject.toml`: Retain the project's
  strict basedpyright diagnostics rather than disabling checks that overlap with Ruff.

- `bd41f51215bb56ea058b3a986ff0c0f0c0ebf15d`, `pyproject.toml`, `uv.lock`, and
  contributor documentation: The `pytest-castcheck` plugin rejects parameterized cast
  targets and intentional pytest test doubles used by this project. A focused run with
  the template configuration failed 27 tests, so the plugin remains omitted.
