# Changelog

Two versions are tracked independently. CLI entries are headed `## X.Y.Z`; control-plane
entries are headed `## control-plane X.Y.Z`. See [RELEASING.md](RELEASING.md).

## Unreleased

## 2.3.0 — 2026-12-29

### CLI

- Maestro E2E for `mobile-flutter`: `agent_builder e2e init|run|regression`, committed
  `.ai/e2e.yaml`, plan metadata `e2e` validation, implementation gate (3 repair rounds),
  evidence under `.ai/local/e2e/`, and `doctor` checks when E2E is enabled.
- `agent_builder work approve` blocks when Maestro is required but `.ai/e2e.yaml` is missing.
- `agent_builder done` refuses stale or missing E2E evidence when the plan declares cases.

### control-plane 2.3.0

- `mobile-flutter` enables E2E by default (opt out via `enabled: false` in `.ai/e2e.yaml`).
- Analysis wave documents the `e2e` metadata block; new `references/maestro.md`.

## 2.2.0 — 2026-12-29

### CLI

- No behavioral CLI changes; version bump tracks the builtin profile pack.

### control-plane 2.2.0

- Compacted `_dart-core` architecture, coding, testing, and validation references; added
  Flutter `ui.md` guidance to `mobile-flutter` and `web-flutter`.
- Dart `lint`/`verify` commands use `dart analyze --fatal-infos`; new rule flags for zero
  analyzer issues and forbidding `TODO` comments and lint suppressions.
- The implementation wave includes the architecture reference and caps repair loops at
  five rounds (`repair_loop.max_rounds`).

## 2.1.0 — 2026-12-29

### CLI

- Scoped `verify` no longer falls back to `dart analyze` when a profile has no `lint` command.
- `project_index` lists Python dependencies from `pyproject.toml` and records `uv` / `poetry` toolchains.
- Detection treats `setup.py` and `requirements.txt` as project markers; `.tox` and `.nox` are excluded from walks.

### control-plane 2.1.0

- New builtin profile `python` (rules, references, workflows, conditional ruff/mypy commands).
- Builtin pack `agent_builder_min_version` raised to `2.1.0`.

## 2.0.0 — 2026-12-16

### Breaking

- Renamed the project, Python distribution, and CLI command from `kcia` to `agent_builder`.
  There is no backward compatibility: old command names, env vars (`KCIA_*`), config paths
  (`~/.config/kcia`, `~/.local/share/kcia`), plugin group (`kcia.providers`), pack gate
  (`kcia_min_version`), builtin pack (`kcia-builtin`), and Jira eligibility label (`kcia`) are
  no longer recognized.
- Install location and shim default to `~/tools/agent_builder` and `~/.local/bin/agent_builder`.
- Environment overrides are `AGENT_BUILDER_HOME`, `AGENT_BUILDER_BIN`, `AGENT_BUILDER_REPO`,
  `AGENT_BUILDER_REF`, and `AGENT_BUILDER_PROFILE_PATH`.

### Migration

- Re-run `agent_builder init --yes` in every repository that was initialized with kcia so
  `.ai/manifest.yaml` and provider adapters are regenerated. `agent_builder doctor` reports
  legacy kcia-generated outputs.

### control-plane 2.0.0

- Builtin pack renamed to `agent_builder-builtin`; pack schema uses `agent_builder_min_version`.

## 1.1.1 — 2026-09-25

### CLI and bundled MCP configuration

- Added a complete README walkthrough for project setup, primary/fallback agents,
  explicit automatic routing, Atlassian OAuth, and Jira cycle operation/recovery.
- Updated Atlassian MCP to v2 HTTP with flat tool exposure and current read-tool
  names. Registration and OAuth login are separate documented steps. Existing v1
  connections need to be registered with the new URL and authenticated again.

## 1.1.0 — 2026-09-25

### CLI

- Added `kcia cycle jira` for local autonomous work on individually labelled `kcia`
  items, scoped to configured Jira projects and the project's Claude MCP connection.
- Configure gitflow PR targets with `--base`; reuse the existing validated workflow
  without internal approval prompts. Keep one PR and session per Jira item until merge.
- Read and repair review observations, push corrections, and resolve only verified
  conversations. Require approval of the current commit and successful checks before merge.
- Persist approval, repair and closure progress; confirm the remote merge before marking
  Jira done and advancing. Add per-project process locking and status inspection.

## 1.0.0 — 2026-09-25

### CLI

- **Breaking:** agent configuration now supports route schema v2 with `primary`,
  ordered `fallbacks`, active target state, and manual pinning. Existing flat
  planner/builder entries continue to resolve, while newly saved repo/global route
  files use schema v2.
- Added OpenCode Go fallback metadata and a curated `kcia agent models opencode`
  profile containing `opencode-go/glm-5.3`, `opencode-go/glm-5.2`,
  `opencode-go/glm-5.3-flash`, and `opencode-go/minimax-m3`; use `--all` to
  inspect non-Go catalog entries.
- Added `kcia agent fallback add/list`, `agent status`, `agent switch`,
  `agent pin`, and `agent unpin`.
- Added the execution coordinator used by waves, ask, skills, Jira reads, and
  ticket fetches. Confirmed quota exhaustion can route to an eligible fallback;
  transition-style Jira syncs remain conservative and do not automatically repeat
  ambiguous remote effects.
- Provider failures are now normalized on `RunResult`, including fatal stream
  errors even when the provider process exits with code 0.

## 0.23.0 — 2026-09-24

### CLI

- Jira work cycles read the parent and all direct subtasks, sort pending subtasks by
  priority, and offer an interactive selection with a default. `--subtask KEY`
  supports explicit selection without an interactive terminal.
- Each selected subtask runs the existing workflow with parent and sibling context.
  `kcia done` synchronizes Jira status and returns to the next subtask selection.
  Cycles can be paused and resumed, and parents close only after Jira confirms all
  subtasks are complete.
- Jira status destinations are configurable; PR workflows default to `In Review`.
  Transition access is scoped to dedicated synchronization calls, while agent waves
  retain read-only access. `sync_status: false` supports read-only cycles.
- Persist closure progress so Git and Jira failures can be retried without repeating
  completed commits or Git steps. Refresh, inspect, and abort Jira cycles through
  the existing `work` subcommands.

- `kcia work abort` now clears per-task `.ai/context/` files (`task.md`, `ticket.md`,
  `plan.md`, `decisions.md`, `current.md`, `milestones.md`, and any `milestones-*.md`
  chunks) so the next task does not inherit stale planner context. Repo-level `project.md`
  is kept.

## 0.4.1 — 2026-08-14

### CLI

- Drop the interim `work run` subcommand. The bare `kcia work` command is the only pipeline
  entry point; single-wave control moves to `--wave <id>` (e.g. `kcia work --wave
  understanding`).

## 0.4.0 — 2026-08-14

### CLI

- **Breaking:** merged `kcia task` and `kcia wave` into `kcia work`. `kcia work "<text>"`
  creates a task and runs the pipeline; bare `kcia work` continues the active task.
  Single-wave control uses `--wave <id>` on the same command (not a separate subcommand).
  Subcommands `show`, `fetch`, `answer`/`inject`, `abort`, `list`, `approve`,
  `plan`, `retry`, `skip`, and `logs` live under the `work` prefix. The old `task` and
  `wave` command groups are removed.

## 0.0.1 — 2026-08-09

First published version. The history before it was discarded, so this entry describes
everything that exists rather than what changed.

### CLI

- `kcia init` — detects the technologies in a repository, writes `.ai/manifest.yaml`,
  composes profile bundles into `.ai/generated/`, renders the Claude/Cursor/AGENTS adapters
  and adds every generated path to the project's `.gitignore`. Idempotent; `--yes` for
  non-interactive runs, `--no-gitignore` to opt out, `--refresh-context` to regenerate
  `project.md`.
- Profiles — `profile list/show/detect/validate/scaffold`, single-parent inheritance capped
  at three levels, profile packs, and per-path resolution through the manifest `roots`.
- Agents — `agent set/show/swap/models`, two roles (`planner`, `builder`) over the Claude
  Code and Cursor adapters, resolved flag → repo → global → catalog. `--live` checks the
  curated catalog against the installed CLI.
- Tasks — `task init/show/fetch/answer/abort`. `--scope <path>` limits which manifest roots
  drive the active profiles; a Jira issue key starts the task in ticket mode and its body is
  fetched into `.ai/context/ticket.md`.
- Waves — `wave list/run/approve/plan/retry/skip/logs`. Five ordered steps, a session in
  `.ai/local/session.json`, a machine-wide lock, prompt composition and per-profile
  validation with retries.
  - The run pauses before `implementation`, the first wave that can change code, and points
    at the plan; `wave approve` records the decision and continues. Exit code `2`.
  - An agent that cannot proceed answers `BLOCKED: <question>`; the wave stops as `blocked`
    rather than being recorded as completed.
  - Ctrl-C terminates the provider subprocess and returns the wave to `pending` (exit code
    `130`); a second Ctrl-C exits immediately.
  - Prompt composition budgets tokens per section and filters profile references per wave
    via `reference_tags`. Over `budget.max_prompt_tokens`, references drop by tag priority
    and a `## Context budget` footer says what was omitted.
  - A live status line reports the wave, role, provider, model, elapsed time, tool calls and
    tokens; `--quiet` turns it off.
- Git — the branching model is chosen once at `kcia init` (git flow, or work on the current
  branch) and stored in `.ai/local/git.yaml`. `kcia work` opens the task's branch by
  itself. `branch start/base/config` stay for manual use. `kcia commit` closes a task with
  two commits — the plan (`docs:`) and the code — after showing the messages and files and
  waiting for confirmation. `--single`, `--dry-run`, `--type`, `--ticket/--no-ticket`,
  `--push`, `--pr`.
- MCP — `mcp catalog/add/remove/list`, per-repository servers with per-role gating, enforced
  on Claude Code through `--mcp-config` and declarative on Cursor.
- Diagnostics — `kcia doctor`: toolchain, provider install and authentication, agent
  readiness, repository state, branch and remote.
- Not implemented yet, these exit 1: `kcia sync`, `kcia ask`, `kcia auth`.

### control-plane 1.5.0

- Builtin profile pack: `_dart-core`, `mobile-flutter`, `web-flutter`, `backend-dart`.
- Five waves with per-wave agent, edit scope, `reference_tags` and a root `budget` block.
- Guardrails, including git left read-only for the agents (`status`, `diff`, `log`) —
  `checkout -b`, `commit` and `push` are the user's, through `kcia branch start` and
  `kcia commit`.
- Provider catalog, MCP catalog, agent roles, and the adapter templates.
