---
name: testing
description: >-
  Adds or updates pytest tests and selects focused verification for changed source,
  fixtures, or test helpers in this repository.
---

# Testing

Read the applicable `conftest.py` files before adding fixtures, and reuse existing
fixtures when they fit the behavior under test. Keep tests organized around the source
or behavior they cover. Use the project's existing test tree fixture and data layout.
Keep fixture definitions in the nearest applicable `conftest.py`, alongside pytest
hooks. Put substantial supporting helpers in a sibling `helpers.py` when appropriate;
tests must not import helpers or types from `conftest.py`.

Use explicit, deterministic test inputs. When changing shared fixtures or helpers,
include affected consumers in focused verification. Follow `CONTRIBUTING.md` for test
and coverage commands, and preserve the configured coverage gates.
