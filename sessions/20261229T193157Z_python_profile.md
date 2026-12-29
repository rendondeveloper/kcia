# Add a builtin `python` profile

Created: 2026-12-29T19:31:57Z
Status: **implemented (2026-12-29)**
Source: https://thepromptshelf.dev/blog/ai-coding-rules-python-2026/ (published 2026-04-11)

## Request (restated)

Add a new profile for Python. Use the linked article as the basis for the rules that coding
agents must follow in Python projects.

## Analysis

### What the article gives

It covers core style, type hints, layout and imports, testing, dependencies, async, and data
models. It has nothing on security, logging configuration, error design, or frameworks
(FastAPI, Django). The page shows no licence, so the rules are written in our own words with
the source cited; its templates are not copied.

### Rules taken as they are

- Python 3.11+, f-strings, `pathlib`, no mutable default arguments, no bare `except`,
  logging instead of `print()`.
- Annotate every parameter and return. Use `X | None`, `list[str]`, `TypedDict` for dict
  shapes, and `Protocol` for structural typing.
- `src/` layout, `tests/unit` and `tests/integration`, absolute imports.
- pytest with fixtures, exact assertions, mocks at system boundaries, no real sleeps.
- Dependencies in `pyproject.toml`, `.venv/`, no exact pins there.
- `asyncio.gather()` for parallel I/O, `asyncio.timeout()`, no blocking calls in async code,
  `httpx.AsyncClient` instead of `requests` in async code.
- Dataclasses for plain data, Pydantic v2 at boundaries, `model_dump()` instead of `.dict()`.

### Rules corrected before adopting them

| Article | Problem | Rule for the profile |
|---|---|---|
| `from __future__ import annotations` in every file | Its reason is Python 3.9, but it requires 3.11+ | Follow the project; do not add it only for style |
| Black, isort, and ruff together | Ruff can format and sort imports too | Use what the project configures; see Q2 |
| f-strings always | Logging calls should defer formatting | f-strings, except `logger.info("x %s", x)` |
| `anyio.to_thread` for CPU-bound work | Threads do not speed up pure-Python CPU work under the GIL | Threads for blocking I/O; processes for CPU work |
| Pydantic `BaseSettings` | Moved to `pydantic-settings` in v2 | Name the right package |
| `requirements.lock` through `uv pip compile` | uv projects use `uv.lock` | Commit the lock file of the project's tool |
| Flat `tests/` and also "mirror `src/`" | Contradictory | Mirror the source tree inside `unit/` and `integration/` |
| Never import functions by name | Opinion, and uncommon in practice | Left out |
| Async tests without a marker | Works only in pytest-asyncio auto mode | Use the marker unless auto mode is configured |
| freezegun instead of `time.sleep()` | It freezes the clock; it does not replace waiting | Inject clocks; wait on events, not on time |

### What the repository needs

- **No Python-specific profile code is needed for the basics.** `file_contains` can inspect
  `pyproject.toml`, so no new predicate is required.
- **The runner has a Dart default.** `waves/validation.py` falls back to `dart analyze` when
  a profile has no `lint` command, and to `dart test` without `test`. Checked: a Python
  project without a linter would run `pytest ... && dart analyze`. This must be fixed.
- **Missing commands are skipped.** A required command that resolves to nothing is not run,
  so lint and type checks can depend on whether the project configures them.
- **Empty suite.** pytest exits 5 with `no tests ran`; this fits `no_tests_signature`.
- **Nested projects.** Discovery recognizes `pyproject.toml` in subdirectories, but not
  `setup.py` or `requirements.txt`. The repository root is always evaluated.
- **Project facts.** `project_index.py` already says "Python project" but lists no
  dependencies or toolchain.

## Questions (answered)

**Q1. Profile id?**
- (a) Recommended: `python`, one general profile. A `backend-python` could extend it later.
- (b) `backend-python`, matching `backend-dart`, for services only.

Answer: (a) `python`.

**Q2. Which formatter and linter for new projects?**
Existing projects always keep the tools they configure.
- (a) Recommended: ruff for linting, formatting, and import order.
- (b) Black + isort + ruff, as in the article.

Answer: (a) ruff for linting, formatting, and import order.

**Q3. Which package manager when the project has no lock file?**
- (a) Recommended: use `.venv/bin/python` when `.venv/` exists, otherwise `python`. Suggest
  uv only for new projects. With `uv.lock` or `poetry.lock`, use `uv run` or `poetry run`.
- (b) Always uv, as in the article. Fails on machines without uv.

Answer: (a) `.venv/bin/python` when present, otherwise `python`; `uv run` or `poetry run` with their lock file.

**Q4. Add short rules the article lacks?**
Recommended: yes, about 15 lines on secrets, input validation, parameterized SQL, unsafe
`eval`/`pickle`/`yaml.load`/`shell=True`, and exception chaining. No framework rules yet.

Answer: Yes.

## Proposed plan

Branch `feat/python-profile` from `master`.

1. **Tests first.** New `tests/test_python_profile.py` and fixtures `python_app` (pyproject),
   `python_uv` (`uv.lock`, ruff, mypy), and `python_legacy` (`requirements.txt`). Cover:
   detection at the root and nested; no hit in Dart or Node fixtures; command resolution per
   tool; no `dart` command in any Python validation plan; empty-suite signature; references
   received by the analysis and implementation waves. Update the two profile-list tests.
2. **Fix the Dart fallback** in `waves/validation.py`: with no `lint`, `verify` runs only the
   tests. Dart profiles declare both commands, so their behavior does not change.
3. **Discovery** in `profiles/detector.py`: add `setup.py` and `requirements.txt` as project
   markers, and exclude `.tox` and `.nox`.
4. **Profile** `control-plane/profiles/python/profile.yaml`, concrete, `extends: null`:
   - Detect, high: `pyproject.toml` with `[project]` or `[tool.poetry]`.
   - Detect, medium: `setup.py` or `requirements.txt`. A `pyproject.toml` that only
     configures tools does not match.
   - Commands: `test` is `python -m pytest`, prefixed according to Q3. `lint` exists only if
     ruff is configured, and `typecheck` only if mypy is.
   - Validation: required `test`, `lint`, `typecheck`, `verify`; globs `**/test_*.py` and
     `**/*_test.py`; pytest empty-suite signature.
   - Adapters: Cursor globs `**/*.py`, nested `CLAUDE.md`, OpenCode instructions.
5. **References**, short and tagged with tags the waves already load:

   | File | Tag | Content |
   |---|---|---|
   | `coding.md` | coding | style, typing, errors, logging |
   | `architecture.md` | architecture | layout, layers, imports |
   | `testing.md` | testing | pytest rules, test first, boundary values |
   | `validation.md` | validation | gate, no blanket `# noqa` or `# type: ignore` |
   | `async.md` | coding | concurrency, timeouts, blocking calls |
   | `data.md` | data | dataclass, TypedDict, Pydantic v2, settings |
   | `environment.md` | validation | dependencies, venv, lock files |
   | `security.md` | coding | secrets, input validation, SQL, unsafe calls |

6. **Workflows:** `feature.md`, `bugfix.md`, `refactor.md`, `pr-review.md`.
7. **Project facts:** list Python dependencies (read with `tomllib`) and the uv or Poetry
   toolchain in `project_index.py`.
8. **Pack and docs:** register the profile in `pack.yaml`, update its description, and raise
   `agent_builder_min_version` to this release, since the profile needs step 2. Update the
   README profile list and the "no profiles detected" hint. Add the changelog entry.

## Validation

- `.venv/bin/agent_builder profile validate control-plane/profiles`
- `.venv/bin/pytest` (full suite)
- `agent_builder init --yes` on a temporary copy of each fixture, plus one real run of the
  resolved `test`, `lint`, and `typecheck` commands in a small uv project.

## Known limits

- In a uv workspace, `uv.lock` is at the root and members cannot see it, because predicates
  are confined to each project. Those members need `commands` in `.ai/manifest.yaml`.
- Python packages inside a Melos, pnpm, or npm workspace are found only if the workspace
  lists them. This already applies to every profile.

## Out of scope

- FastAPI, Django, and data-science profiles.
- **Existing Dart bug found during analysis:** `test/**/*_test.dart` is matched against
  paths from the repository root, so changed tests in `apps/x/test/` never match. In a Dart
  monorepo they enter the scoped run only if the plan declares them. Suggested home: the
  Dart guardrails plan (`20261229T192513Z_wip.md`).

## Version

**2.1.0 (minor)** — new builtin `python` profile and validation fix for non-Dart profiles;
CLI and control-plane bumped together.

Commit without AI attribution. Push only after an explicit "ok".
