# Plan: resilient test → repair loop in the implementation wave, with visible phases

Status: **implemented** (2026-09-28). Version: CLI **1.3.0** (minor), control-plane **1.10.0** (minor).
(Renamed from the working file `20260928T165146Z_wip.md`.)
Date: 2026-09-28.

## Request (restated)

1. While the `implementation` wave runs, kcia must be resilient to failing tests:
   run the tests, and if any fail, hand the failure output to the **builder** so it
   repairs the code, then re-run the tests — cyclically, until every test passes.
2. The user must be told, in the terminal, that some tests failed and are being
   repaired, and when the cycle finally passes.
3. The terminal must show which **phase** the wave is in: the builder is
   *implementing*; then it moves to *testing* (running the tests); on failure it
   moves to *repairing* (builder fixing), and back to *testing*, visibly repeating
   the cycle each round.

## Analysis of the current code

### What already exists

`waves/runner.py` already has a validate-and-retry block for waves with
`validation: required` (only `implementation` in `control-plane/waves/waves.yaml`),
duplicated in two places:

| Path | Location | Behavior |
|---|---|---|
| Single-profile | `run_wave`, `runner.py:430-502` | `build_validation_plan` → `run_validation(plan, retry_limit=1)`; on failure, formats the errors (`_format_validation_failures`), rebuilds the prompt with `validation_error=...`, calls the builder again, re-runs only the failed profiles. Hard-coded `retry_limit = 3`. |
| Multi-profile (per `execution:` block entry, parallel threads) | `run_wave_for_profile`, `runner.py:781-876` | Same loop, scoped to one profile's steps and workspace. Hard-coded `retry_limit = 3`. |

`waves/validation.py` runs each step with `subprocess.run(..., capture_output=True)`,
ordered `lint → test → verify → build …` (`COMMAND_ORDER`), and already recognises a
profile's "no tests exist yet" signature (`no_tests_signature`) and turns it into a
"create a test suite" instruction.

Every built-in profile runs the **whole** suite: `test: "dart test"` /
`"flutter test"`, `verify: "dart test && dart analyze"` /
`"flutter test && flutter analyze"`, `lint: "dart analyze"` / `"flutter analyze"`.

The prompt template `control-plane/waves/prompts/implementation.md.j2` already renders a
`Previous validation failed:` section when `validation_error` is set.

Terminal progress: `commands/work.py:_ProgressReporter` owns a `WaveProgress`
(single line) or `MultiWaveProgress` (one line per profile) from `waves/progress.py`.
It is started once via `on_wave_start` and fed provider stream events via `on_event`.

`git/cycle.py` records the open work cycle's `branch` and `base_branch` in
`.ai/local/cycle.json` — usable as the diff base for "tests changed by this task".

### Gaps against the request

1. **The last repair is never validated.** In both loops the order per iteration is
   *validate → (fail) → repair*. On the 3rd iteration the builder repairs, the loop
   ends, and the `else:` raises `validation failed` **without re-running the tests**
   on that repair.
2. **Bounded at 3, not "until they pass".** The cap is hard-coded; the existing
   profile field `validation.retry_limit` (`profiles/schema.py:55`) is declared but
   **never read**.
3. **No phase visibility.** The progress line shows
   `implementation · builder · … — <activity>` the whole time; while tests run
   nothing tells the user that tests are running, failed, or are being repaired.
4. **Runs the whole repository suite.** Validation always runs the full `test`
   (and `verify`) command, not just the tests this task created or modified.
5. **Duplicated logic.** The two loops are near-copies. (Minor: the multi-profile
   loop starts from `validation_error` rather than the latest error, and does not
   accumulate usage for repair calls.)
6. **No record of the cycle in the session.** `kcia work status` cannot show
   "repairing, round 2".
7. **Not cancellable during tests.** `subprocess.run` blocks; Ctrl-C cannot stop a
   running test command cleanly — which matters much more once the loop has no limit.

## Open questions — round 1 (answered 2026-09-28)

**Q1. Unbounded or with a safety cap?**
> Answer: **No limit.** The loop runs until all checks pass; only the user (Ctrl-C /
> `kcia work abort`) stops it.
> Interpretation applied: no default cap and **stall detection does not stop the
> loop** — it only prints a visible warning (see §4) so the user can decide to
> interrupt.

**Q2. Where should the cap live?**
> Answer: **Both** (wave + profile).
> Interpretation applied (reconciling with Q1): an *optional* cap may be set in
> `waves.yaml` (`repair_loop.max_rounds`) and overridden per profile
> (`validation.retry_limit`); **unset means unlimited**, and the shipped defaults
> leave it unset. The existing `retry_limit: 3` lines in `_dart-core` and
> `backend-dart` are removed so built-in profiles become unlimited as requested.

**Q3. Only `test`, or every required validation command?**
> Answer: **All of `lint`, `test` and `verify`.**

**Q4. Guardrail against fixing by weakening tests?**
> Answer: **"No, never"** — interpreted as: the builder must **never** delete, skip,
> or weaken tests to make them pass. The guardrail is added to the repair prompt.
> *(If you meant "never add this guardrail", say so in Q-B below.)*

**Q5. How much of the test log goes to the builder?**
> Answer: **Only the tests the task generated or modified, not every test in the
> repository.**
> Interpretation applied: the *test* phase itself is scoped to the task's
> new/modified test files, so only their output reaches the builder. The full log
> is still written to `.ai/local/validation/…` and a size safeguard (tail of the
> output) stays as a backstop against a single huge log.

## Open questions — round 2 (answered 2026-09-28)

**Q-A. Scope of `lint` and `verify`.**
`test` becomes "only changed/new test files". What about the others?
Proposed:
- `lint` → run on the **changed files** only (`dart analyze <files>` /
  `flutter analyze <files>`), so pre-existing issues elsewhere in the repo never
  enter the loop;
- `verify` → the scoped test + scoped lint (today it is literally
  `test && analyze` over everything).
Alternative: keep `lint` package-wide (it is fast and catches breakages the change
caused in *other* files, e.g. a renamed symbol still used elsewhere).

> Answer: **All packages.**
> Interpretation applied: `lint` is **not** scoped to changed files — it runs
> package-wide in every active profile (the profile's normal `lint` command).
> `verify` = scoped tests (Q5) + package-wide lint, so the whole test suite is still
> never run.

**Q-B. Confirm Q4 interpretation** — "the builder must never weaken/delete/skip
tests" (guardrail added). Yes / no?

> Answer: "I agree" (the reply was labelled Q-C a second time; applied to both Q-B
> and Q-D, since it agrees with the proposal in each). Guardrail stays.

**Q-C. What if the task changed no test files at all?**
Proposed: treat it like today's empty-suite signal — the builder is told to write
tests covering its changes, then the loop continues. Alternative: skip the test
phase and only lint.

> Answer: **Nothing, if the ticket did not ask for tests.**
> Interpretation applied: "the ticket asked for tests" = the approved plan's
> metadata block declares `affected_files.tests` (already part of the analysis
> contract, parsed by `waves/plan_metadata.py`).
> - No changed test files **and** no `affected_files.tests` → the test phase is
>   skipped (lint still runs); the terminal says `no tests in scope — skipped`.
> - `affected_files.tests` declared but those files are missing → the builder is
>   told to write them (reuses the empty-suite message), and the loop continues.
> - The test scope is the union of changed test files and the plan's declared
>   `affected_files.tests` that exist.

**Q-D. Diff base for "modified tests".**
Proposed: files changed versus the cycle's `base_branch` merge-base
(`.ai/local/cycle.json`) plus uncommitted and untracked files; with no open cycle
(`current-branch` flow), versus `HEAD` plus uncommitted/untracked. OK?

> Answer: **I agree** (see Q-B note).

## Proposed plan

### 1. Data (control-plane)

- `control-plane/waves/waves.yaml` → `implementation` gains:
  ```yaml
  repair_loop:
    # max_rounds: unset = unlimited (Q1). Set a number to cap it.
    stall_warning_rounds: 3   # identical failure N rounds in a row → warn, keep going
    scope: changed            # changed | all — which tests/files are validated (Q5)
  ```
- Profiles gain a scoped-command form and a test-file matcher (in `_dart-core`,
  `mobile-flutter`, `web-flutter`, `backend-dart`):
  ```yaml
  validation:
    required_commands: [lint, test, verify]
    test_file_globs: ["test/**/*_test.dart", "integration_test/**/*_test.dart"]
    scoped_commands:
      test:   "dart test {test_files}"
      verify: "dart test {test_files} && dart analyze"   # lint stays package-wide (Q-A)
      # `lint` has no scoped form: the normal `dart analyze` runs package-wide.
  ```
  (`flutter …` equivalents for Flutter profiles; `command_overrides` for `fvm`
  continue to apply by prefix-rewriting as today.) `retry_limit: 3` is removed
  from `_dart-core` and `backend-dart` (Q2).
- `profiles/schema.py`: `retry_limit: int | None = None`, new optional
  `test_file_globs: list[str]`, `scoped_commands: dict[str, str]`; the only
  placeholder is `{test_files}`, validated at pack-load time (unknown placeholders
  rejected).
- `waves/definitions.py`: parse `repair_loop` into a frozen `RepairLoopConfig`.
- Bump `control-plane/VERSION` (minor: new wave + profile fields).

### 2. Changed-file discovery

New `cli/src/kcia/waves/changes.py`:
- `changed_files(repo_root) -> list[Path]` using the Q-D base (`git diff
  --name-only <merge-base>`, `git diff --name-only`, `git ls-files --others
  --exclude-standard`), deduplicated, deleted files dropped.
- Split per profile using the manifest `roots` (reuse `profiles/resolver` matching)
  and, for tests, the profile's `test_file_globs`.
- Recomputed at the start of **every** testing round, so tests the builder writes
  during a repair round are picked up.

### 3. Validation plan and execution

`waves/validation.py`:
- `build_validation_plan(..., scope="changed")` renders `scoped_commands` with the
  profile's file lists (paths relative to the profile cwd, shell-quoted). A profile
  without `scoped_commands` falls back to its normal command (whole suite) — so
  third-party packs keep working.
- Test scope per profile = changed test files ∪ existing files from the plan's
  `affected_files.tests` (via `plan_metadata.load`), filtered to the profile's roots.
- Empty test scope and no `affected_files.tests` → `test` step dropped and the
  test part of `verify` dropped (only its lint part runs); reported as skipped
  (Q-C).
- `affected_files.tests` declared but missing on disk → synthetic failure reusing
  the empty-suite message, so the builder writes them (Q-C).
- `lint` always uses the profile's normal, package-wide command, for every active
  profile (Q-A).
- `run_validation` gains `on_step_start(step)` / `on_step_end(step, ok)` callbacks
  and `should_cancel`; switches to `Popen` in its own process group with polling so
  Ctrl-C kills the running test command and the wave returns to `pending`
  (`WaveCancelled`, as today).
- Full output of each failing step written to
  `.ai/local/validation/<wave>[-<profile>]-round<N>-<command>.log`; the prompt gets
  that path plus the last 200 lines / 16 KB as a safety backstop.

### 4. Shared validate → repair loop

New `cli/src/kcia/waves/repair_loop.py`, replacing both inline loops in `runner.py`:

```python
def run_repair_loop(
    *, wave, session, plan_factory, repair, config, on_phase, should_cancel,
) -> RepairLoopOutcome
```

- Order is **validate → repair → validate …**, so every repair is validated (fixes
  gap 1). Exits only on: all steps pass, optional `max_rounds` reached (unset by
  default), or cancellation.
- `plan_factory(failed_profiles | None)` → steps (caller decides repo vs one
  profile); `repair(error_text, round_no)` → invokes the builder with the caller's
  `RunRequest` shape and returns the result so usage is accumulated in both paths.
- Stall detection: signature = `(profile_id, command_name, exit_code, last ~20
  normalized lines)`. After `stall_warning_rounds` identical rounds it emits a
  warning phase event and **continues** (Q1).
- Per-round state saved in the session:
  `waves[wave]["validation"] = {"round": n, "phase": "...", "last_failures": [...],
  "log_paths": [...]}` (and under `profile_runs` for multi-profile).
- The `if wave.id != "implementation": raise` special case becomes "waves without
  `repair_loop` validate once and fail on error".

### 5. Terminal: visible phases

New kcia-side event in `waves/progress.py`:

```python
@dataclass(frozen=True)
class PhaseChange:
    phase: Literal["implementing", "testing", "repairing", "passed", "stalled"]
    round: int              # 0 = initial implementation pass
    detail: str = ""        # e.g. "flutter test (mobile-flutter, 3 files)"
    profile_id: str | None = None
```

- `WaveProgress` / `MultiWaveProgress` get `phase(event)`: header shows the phase and
  round (`implementation · builder · provider/model [testing · round 2]`); each
  transition prints a **persistent** line so history stays in scrollback:
  ```
  ✓ implementing done (3m12s, 41 tool calls, 7 files)
  ▶ testing · round 1 · lint (mobile-flutter) · test (mobile-flutter, 2 test files)
  ✗ 2 tests failing in mobile-flutter — handing to builder for repair
  ▶ repairing · round 1 · builder fixing 2 failures
  ▶ testing · round 2 · test (mobile-flutter, 2 test files)
  ⚠ same failure 3 rounds in a row — still repairing; Ctrl-C to stop (log: .ai/local/validation/…)
  ✓ all checks passed after 3 repair rounds
  ```
- During `testing`, the spinner activity shows the command currently running
  (from `on_step_start`), since no provider events arrive then.
- Off a TTY: same persistent lines, no escape codes. Multi-profile: per-profile
  slot phase/round, persistent lines prefixed with the profile id.
- `commands/work.py:_ProgressReporter` gains `phase(event)`; a new `on_phase`
  callback is threaded `run_wave` → `run_wave_for_profile` → `run_repair_loop`
  (same pattern as `on_event`). `--quiet` prints only persistent lines.
- `kcia work status` shows `validation: repairing (round 2)`.

### 6. Prompt: repair instructions

`control-plane/waves/prompts/implementation.md.j2`, when `validation_error` is set,
renders a **repair** section: round number; failing command(s), cwd, exit code,
truncated output, full-log path; "Fix only what makes these fail; do not
re-implement the plan"; and the Q4 guardrail: **never delete, skip, or weaken
existing tests — fix the code under test** (unless the approved plan declares that
test obsolete). Round number passed through `build_prompt_with_stats`
(`waves/prompts.py`).

### 7. Tests

- `tests/test_repair_loop.py` (new), fake validation runner + fake builder:
  passes first time (no repair); fails then passes (re-validated); no default
  cap — keeps looping past 3 rounds until pass; optional `max_rounds` respected;
  profile `retry_limit` overrides wave; stall warning emitted and loop continues;
  only failed profiles re-validated; cancellation during a test step → `pending`;
  multi-profile path accumulates usage.
- `tests/test_changes.py` (new): changed-file discovery vs base / uncommitted /
  untracked; per-profile split; test-glob filtering; tests created mid-loop picked
  up next round.
- `tests/test_waves.py`: `repair_loop` parsing; scoped command rendering with
  quoting; fallback to whole-suite command when `scoped_commands` absent;
  no tests in scope and none declared → test skipped, lint still runs;
  declared-but-missing tests → empty-suite message; lint never scoped;
  log file written + truncation.
- `tests/test_profiles.py`: new profile fields, placeholder validation.
- `tests/test_progress.py`: `PhaseChange` rendering (TTY/non-TTY, single/multi).
- Existing validation tests adjusted to the moved functions.

### 8. Docs

- `CLAUDE.md` Waves paragraph: `repair_loop` block and scoped validation.
- Profile references mentioning validation (`_dart-core/references/validation.md`)
  updated for scoped commands.

### 9. Version

- `cli/src/kcia/__init__.py:VERSION` 1.2.0 → **1.3.0** (minor): new user-visible
  capability (unlimited repair loop, scoped validation, phase display); backwards
  compatible — packs without `scoped_commands` fall back to their normal commands.
  `tests/test_version.py` updated.
- `control-plane/VERSION`: minor bump.

### Files expected to change

- `control-plane/waves/waves.yaml`, `control-plane/waves/prompts/implementation.md.j2`,
  `control-plane/VERSION`, `control-plane/profiles/{_dart-core,backend-dart,mobile-flutter,web-flutter}/profile.yaml`,
  `control-plane/profiles/_dart-core/references/validation.md`
- `cli/src/kcia/waves/{definitions,runner,validation,progress,prompts}.py`,
  new `cli/src/kcia/waves/{repair_loop,changes}.py`, `cli/src/kcia/profiles/schema.py`
- `cli/src/kcia/commands/work.py`, `cli/src/kcia/__init__.py`
- `tests/test_repair_loop.py`, `tests/test_changes.py` (new), `tests/test_waves.py`,
  `tests/test_profiles.py`, `tests/test_progress.py`,
  `tests/test_multi_profile_runner.py`, `tests/test_version.py`
- `CLAUDE.md`

### Out of scope

- The unrelated draft `sessions/20260928T144908Z_wip.md` (branch cleanup).
- Running test suites in parallel across profiles within one round.
- Retrying provider/network failures (already handled by `execution/routing.py`).
