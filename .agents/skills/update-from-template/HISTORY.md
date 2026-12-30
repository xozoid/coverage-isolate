# Template update history

Template-Source: `xozoid/python-template`

Template-Revision: `0030edeab484b22453a1ddc9e3ba14763bb1cd54`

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
  `0030edeab484b22453a1ddc9e3ba14763bb1cd54`, including the coverage and isolated-test
  checklist changes. The skill remains inapplicable after adoption and is still
  intentionally omitted.

- `70707cf5461cab757f9f3274753c34f67880d4bd`, `tests/conftest.py`: The template adds a
  fixture that copies test data based on test names. This project uses its own test tree
  fixture and existing data layout, so the additional fixture is unnecessary.
- `7b94d5fe2b82b012bada2e4c548f928149a04583`, `.github/workflows/ci.yml`,
  `pyproject.toml`, and contributor documentation: The template enables its installed
  coverage-isolate plugin for isolated coverage. This project develops that plugin and
  already tests its behavior extensively; its aggregate coverage run deliberately
  disables the plugin. Preserve the project-specific coverage workflow and dependencies.
