# agent_builder

**Control plane + CLI** that drives your existing agent tools (Claude Code, Cursor, Ollama)
through a structured, auditable pipeline — without calling a hosted LLM API directly.

You install agent_builder **once** on your machine. Each project only gets a `.ai/` directory
(gitignored) when you run `agent_builder init`.

---

## Quickstart

Every step, in the order you actually run them. Each one is explained in detail in
[Step by step](#step-by-step) below. For Jira automation, follow the
[complete project-to-cycle example](#complete-example-project-setup-fallbacks-atlassian-and-cycle-mode).

**Before you start:** Python 3.11+, `git`, and whichever provider you plan to use —
`claude` and/or `cursor-agent` (hosted CLIs you already pay for), or a local **Ollama**
daemon for fully offline runs. Details in [What you need](#1-what-you-need).

```bash
# ── Once per machine ────────────────────────────────────────────────────────
# 1. Install agent_builder.
curl -fsSL https://raw.githubusercontent.com/rendondeveloper/agent_builder/master/scripts/install.sh | bash

# 2. Check the machine: Python, git, provider CLIs, logins.
agent_builder doctor

# 3. Choose who runs the waves. Do this BEFORE `agent_builder init`.
agent_builder agent models                                    # what each provider offers
agent_builder agent set planner claude --model claude-opus-5
agent_builder agent set builder cursor --model composer-2.5
agent_builder agent show

# ── Once per project ────────────────────────────────────────────────────────
cd /path/to/your/project

# 4. Detect technologies, write the manifest, generate adapters, pick the git flow.
agent_builder init                                            # idempotent; rerun any time

# ── Once per task ───────────────────────────────────────────────────────────
# 5. Start a task — from a prompt, or from a Jira issue.
agent_builder work "fix the overflow on the profile screen"

# 6. Run the waves. The branch is opened automatically; the run pauses before
#    touching your code.
agent_builder work

# 7. Read the plan, then let the build run.
agent_builder work plan
agent_builder work approve

# 8. Inspect progress and token usage.
agent_builder work show

# 9. Review the diff, then close the task. Nothing is committed until you confirm.
git diff
agent_builder done

# ── Flutter mobile E2E (optional) ───────────────────────────────────────────
# For apps using the mobile-flutter profile with Maestro:
agent_builder e2e init          # once per repo — commits `.ai/e2e.yaml`
agent_builder e2e regression    # full suite, manual (not part of `work`)
```

That is the whole loop. Steps 1–3 are done once ever, step 4 once per repository,
steps 5–9 once per piece of work.

---

## Complete example: project setup, fallbacks, Atlassian and cycle mode

This example uses `sport_monitor`, Jira project `SPRTMNTRPP`, and PR target `develop`.
Substitute your checkout, Jira site/project key and existing branch names. Use agent_builder
**1.1.1 or later** for the Atlassian v2 configuration below. All project commands run
from the same repository root in a local macOS/Linux terminal.

### A. Install agent_builder and sign in to the provider CLIs

Install once, following [Install](#2-install), then check the executable:

```bash
agent_builder --version
which agent_builder
cd /path/to/sport_monitor

# Provider account logins; these do not authenticate Atlassian.
claude auth login
cursor-agent login
opencode auth login

# GitHub owns PR creation, review inspection, thread resolution and merge.
gh auth login
gh auth status
```

In OpenCode's login flow, connect the OpenCode Go account you intend to use. Authenticate
every provider selected below before starting unattended work. agent_builder does not purchase a
subscription or turn an unavailable model into an included one.

### B. Assign the primary and fallback agents per project

Inspect agent_builder's catalog; the model IDs below are examples from the bundled catalog,
and must also be available to your provider account:

```bash
agent_builder agent models claude
agent_builder agent models cursor
agent_builder agent models opencode

# Set primaries first: agent set replaces that role's saved route.
agent_builder agent set planner claude --model claude-opus-5 --scope repo
agent_builder agent set builder cursor --model composer-2.5 --scope repo

# Add ordered backups to the same project scope.
agent_builder agent fallback add planner opencode --model opencode-go/glm-5.3 --billing-profile opencode-go --scope repo
agent_builder agent fallback add builder opencode --model opencode-go/glm-5.3-flash --billing-profile opencode-go --scope repo

agent_builder agent fallback list
agent_builder agent status --json
```

`--scope repo` saves to `.ai/local/agents.yaml`; omitting it saves globally. Repeating
`fallback add` for the same provider/model reports a duplicate. To add another backup,
run it with a different model; the list order supplies the manual selection indices.
`--billing-profile` identifies the account family, without changing billing or credentials.

**Enable automatic routing explicitly.** Adding a fallback leaves `automatic` off.
Edit the existing `.ai/local/agents.yaml` and set `automatic: true` for both roles.
The resulting configuration for this example is:

```yaml
schema_version: 2
agents:
  planner:
    primary:
      provider: claude
      model: claude-opus-5
    fallbacks:
      - provider: opencode
        model: opencode-go/glm-5.3
        billing_profile: opencode-go
    automatic: true
    active_index: 0
    manual_pin: false
  builder:
    primary:
      provider: cursor
      model: composer-2.5
    fallbacks:
      - provider: opencode
        model: opencode-go/glm-5.3-flash
        billing_profile: opencode-go
    automatic: true
    active_index: 0
    manual_pin: false
```

For a manual change, pause a running cycle with Ctrl-C first, then choose the target:

```bash
agent_builder agent switch builder --to fallback --index 1 --scope repo
agent_builder agent switch planner --to fallback --index 1 --scope repo
agent_builder agent status --json

# Return either role to its primary.
agent_builder agent switch builder --to primary --scope repo
agent_builder agent switch planner --to primary --scope repo
```

These changes affect subsequent provider calls; they do not transfer a running provider
process. Set a role's `automatic: false` when you want to prohibit further automatic
switching. The coordinator retries on confirmed quota exhaustion, not on arbitrary errors.
It currently starts each new operation from the configured active target: a fallback chosen
inside a failed operation is not a persistent timer-based switch. There is no universal live
90% quota warning or reset countdown across all subscriptions. `agent status` shows routing
configuration, not remaining subscription allowance.

In cycle mode, Jira reads/transitions always use the local Claude primary connection,
including when the planner's coding work uses an OpenCode fallback. Losing Claude/Atlassian
access pauses Jira synchronization; another coding provider cannot supply that OAuth login.

### C. Initialize the project and its gitflow

The example assumes `main` and `develop` already exist locally or as known remote branches:

```bash
git fetch origin
agent_builder init --gitflow --main-branch main --develop-branch develop --on-done pr
agent_builder branch config
agent_builder agent show
```

Initialization detects technologies and writes the workflow manifest and provider adapters.
It may change `.gitignore`; review and commit your setup changes before starting the cycle.
Cycle mode requires a clean checkout and no unfinished interactive task. It fast-forwards
the base and creates a dedicated branch for each item.

### D. Connect Atlassian in this project's terminal

Enable the server for agent_builder, then register the **same URL** in Claude's local scope:

```bash
agent_builder mcp add atlassian
claude mcp add --scope local --transport http atlassian 'https://mcp.atlassian.com/v2/mcp?tools=all'
claude mcp login atlassian
```

Complete the browser consent using the account with access to your Jira site. If your
Claude version has no `mcp login`, run `claude`, enter `/mcp`, select `atlassian` and
complete authentication, then exit Claude and return to this terminal.

If registration says **“server already exists”**, inspect it with `claude mcp get atlassian`.
When it already uses the exact URL above, keep it and authenticate. When migrating an old
local SSE/v1 entry, replace just that entry from this project directory, then sign in again:

```bash
claude mcp remove atlassian --scope local
claude mcp add --scope local --transport http atlassian 'https://mcp.atlassian.com/v2/mcp?tools=all'
claude mcp login atlassian
agent_builder mcp add atlassian
```

Do not remove an entry from a different scope without checking it. `--scope local` is
Claude's private configuration for this project; it is separate from agent_builder's `--scope repo`.
OAuth credentials remain managed by Claude, not in `.ai/` or a Git remote URL.

Verify from the same directory:

```bash
claude mcp list
agent_builder mcp list --role planner
agent_builder doctor
```

`claude mcp list` must show a connected server. agent_builder's “enabled” status and Claude's account
login alone do not prove Atlassian authorization. For a read-only smoke check, open `claude`
and ask: “Using Atlassian, read SPRTMNTRPP-146 on softwarecosta.atlassian.net; show its summary
and status without changing anything.” Exit after verifying the result. `agent_builder work KEY`
starts real work and status synchronization, so it is not a connection-only check.

agent_builder uses HTTP v2 with `?tools=all` to retain explicit per-tool permissions, including reading
available Jira transitions. Both registered and generated URLs must match. See the official
[Atlassian setup](https://support.atlassian.com/atlassian-ai-gateway/docs/get-started-with-the-atlassian-remote-mcp-server/),
[v2 tool exposure](https://support.atlassian.com/atlassian-ai-gateway/docs/supported-tools/),
and [Claude MCP scopes/authentication](https://code.claude.com/docs/en/mcp).

### E. Scope Jira and configure its workflow states

Merge this block into `.ai/manifest.yaml`, keeping the generated profiles and other fields:

```yaml
integrations:
  jira:
    enabled: true
    base_url: https://softwarecosta.atlassian.net/
    project_keys: [SPRTMNTRPP]
    sync_status: true
    states:
      start: In Progress
      approval: Waiting for Approval
      finish: Done
      parent_finish: Done
```

Replace the status names with your project's actual destinations. `approval` must be a
reachable review state; `finish` must be in Jira's done category. These are workflow status
names, which may differ from board column titles. agent_builder requires direct transitions and
reports missing/ambiguous transitions instead of inventing them.

Add the exact label `agent_builder` in Jira to each item you authorize. A labelled story does not
authorize its unlabelled subtasks. agent_builder reads the parent/siblings for context, chooses
eligible subtasks by priority, and only closes a parent after every child is done.

### F. Start and observe the continuous cycle

```bash
# Review setup changes and commit them as appropriate before this command.
git status --short

# Set PR target, persist gitflow + PR mode, and process continuously.
agent_builder cycle jira --base develop --loop
```

The terminal remains occupied. In another terminal at the same project root, inspect:

```bash
agent_builder cycle jira --status
agent_builder work show
agent_builder work list
agent_builder work logs implementation
```

The expected sequence is:

```text
Find labelled item -> read ticket/family -> In Progress
-> dedicated branch -> analysis and plan -> implement and validate
-> commit/push -> PR to develop -> Waiting for Approval
-> repair review observations -> validate/push -> resolve corrected threads
-> approval of current commit + successful checks -> verified merge
-> Done -> update base -> next eligible item
```

Internal plan approval is skipped; PR review remains human. A reviewer approves on GitHub.
agent_builder does not approve its own PR. After new corrections, it waits for approval of the new
commit. General comments remain visible; only review threads can be resolved. Genuine
blockers and failed validation still pause work.

### G. Pause, resume, bound the run and recover

| Goal | Action from the project root |
|---|---|
| Pause without losing progress | Press Ctrl-C in the cycle terminal. |
| Resume work, review polling or closure | `agent_builder cycle jira --loop` |
| Stop after one item has merged | `agent_builder cycle jira --loop --max-items 1` |
| Run continuously with no item cap | `agent_builder cycle jira --loop --max-items 0` (the default) |
| Change polling interval | `agent_builder cycle jira --loop --wait-seconds 30` (persisted) |
| Process until an approval wait or empty queue, then exit | `agent_builder cycle jira` |
| Inspect saved PR URL and closure progress | `agent_builder cycle jira --status` |
| Refresh the ticket after Jira edits, while paused | `agent_builder work fetch` |
| Answer a blocker, then resume | `agent_builder work answer "Use the existing API contract"`, then `agent_builder cycle jira --loop` |
| Change the next PR target | Finish the active item first, then `agent_builder cycle jira --base release --loop` using an existing branch. |

`--max-items` counts merged items, not polls or PRs opened. With `--loop`, an empty queue
keeps polling for new labelled work. Only one cycle process can run per repository;
separate repositories have separate locks and local state.

If a provider expires its login, reauthenticate that provider and resume. If Atlassian
reports “not authorized in this non-interactive session”, complete its OAuth flow in
Claude first. If GitHub checks are pending, the cycle waits; if a PR is closed without a
merge, Jira remains open and the cycle reports it. Resolve branch conflicts or diverged
local state before resuming. A failed Jira transition after merge resumes closure without
creating another PR or repeating successful commits.

For cycle mode, use `agent_builder cycle jira --loop` to resume PR handling; `agent_builder done` does not
replace the review/merge poller. To stop attending work, keep the process stopped and
remove `agent_builder` from queued Jira items. `agent_builder work abort` can discard a task **before** a
closure checkpoint exists; it keeps code/branch changes and does not undo Jira transitions.
A pending PR/closure checkpoint prevents abort; stopping the process preserves it.
There are no `cycle pause`, `cycle stop` or `cycle reset` commands in this release.

[Detailed cycle design and recovery notes](docs/plans/2026-09-25-jira-autocycle.md).

---

## Step by step

### 1. What you need

- Python 3.11+
- `git` — required. agent_builder branches and commits through the `git` binary in your repository.
- `gh` — **optional**, only when git flow is configured to open a PR on `agent_builder done` (install: <https://cli.github.com>).
- A **provider**, installed and reachable, for each role you use.

agent_builder does not call Anthropic, OpenAI, or Cursor APIs directly. For hosted providers it
shells out to the CLI you already have; for Ollama it talks to your local daemon over HTTP
and runs its own tool loop. In all cases the provider — and its session, when there is one —
is a hard requirement, not an optional integration:

| Provider | What agent_builder checks | Install | Log in | Check |
|---|---|---|---|---|
| Claude Code | `claude` on `PATH` | `npm i -g @anthropic-ai/claude-code` or `brew install --cask claude-code` | `claude auth login` | `claude auth status` |
| Cursor | `cursor-agent` on `PATH` | install Cursor, enable the CLI from the command palette | `cursor-agent login` | `cursor-agent status` |
| Ollama (local) | daemon at `OLLAMA_HOST` (default `http://127.0.0.1:11434`) | `brew install ollama` then `ollama serve` | none | `curl $OLLAMA_HOST/api/version` |

The default setup uses **both** hosted CLIs: `planner` on Claude Code and `builder` on
Cursor. One provider is enough if you point both roles at it (`agent_builder agent set builder claude
…`, or both at Ollama with different local models). Billing is whatever those subscriptions
already cost you — agent_builder adds none of its own. Ollama runs on your hardware; agent_builder only needs
the daemon reachable, not the `ollama` binary itself.

**`agent_builder doctor` answers all of this for your machine** once agent_builder is installed: Python and
git, whether each provider is installed and authenticated (and as whom), whether your
configured agents can actually run, and whether the repository is initialized. Run it right
after installing, and again whenever anything looks wrong.

```
Providers
  ✓ claude: authenticated as you@example.com (pro)
  ✓ ollama: authenticated as http://127.0.0.1:11434 (ollama 0.5.0)
  ! cursor: not installed
      Instala Cursor y habilita el CLI desde la paleta de comandos.

Agents
  ✓ planner: claude/claude-opus-5 (global)
  ✗ builder: cursor/composer-2.5 (global)
      `cursor` is not installed, so this role cannot run.
```

You do not need to remember to run it: `agent_builder work` performs the same check for the
configured roles **before the first wave**, and refuses to start with the install or login
hint. That matters because the builder's provider is not exercised until the fourth wave —
without the upfront check, three planner waves would burn tokens before a missing
`cursor-agent` surfaced.

### 2. Install

```bash
curl -fsSL https://raw.githubusercontent.com/rendondeveloper/agent_builder/master/scripts/install.sh | bash
```

That clones agent_builder to `~/tools/agent_builder`, builds its virtualenv, installs the CLI, and links a
`agent_builder` shim into `~/.local/bin`. agent_builder is installed **from a git clone**, not with `pipx` —
the CLI needs `control-plane/` on disk next to `cli/` (see
[Why not `pipx install`](#why-not-pipx-install)). Keep `~/tools/agent_builder`: it is your
distribution copy, not a disposable checkout.

**Variants**

| Want | Command |
|---|---|
| install somewhere else | `AGENT_BUILDER_HOME=~/src/agent_builder AGENT_BUILDER_BIN=~/bin curl -fsSL .../install.sh \| bash` |
| update later | `~/tools/agent_builder/scripts/install.sh update` |
| uninstall | `~/tools/agent_builder/scripts/install.sh uninstall` |

**Verify**

```bash
agent_builder --version        # e.g. agent_builder 0.0.1
agent_builder profile list     # backend-dart, mobile-flutter, python, web-flutter
```

If `profile list` is empty, the CLI cannot find `control-plane/` — you are running a
`agent_builder` from somewhere else. Check `which agent_builder`; it should point at `~/.local/bin/agent_builder`.
If `~/.local/bin` was not already on your `PATH`, the installer appends it to your shell
rc and tells you to `source` it.

### 3. Choose your agents

The agents are what actually run every wave, and they are *not* part of `agent_builder init`. Skip
this step and the pipeline silently falls back to catalog defaults — you can burn a full run
on a model you never chose. `agent_builder init` closes by printing the agents it will use, so check
that line before starting a task.

```bash
agent_builder agent models              # every provider, its models, tier and what each is best for
agent_builder agent models claude       # one provider
agent_builder agent models opencode     # curated OpenCode Go fallback profile
agent_builder agent models opencode --all
agent_builder agent models --json       # same data, scriptable
agent_builder agent models --live       # ask the installed CLI and flag stale catalog entries

agent_builder agent set planner claude --model claude-opus-5
agent_builder agent set builder cursor --model composer-2.5
agent_builder agent fallback add planner opencode --model opencode-go/glm-5.3
agent_builder agent fallback add builder opencode --model opencode-go/glm-5.3-flash
agent_builder agent show

# Local models via Ollama — any tag you have pulled works; no catalog edit required.
agent_builder agent set planner ollama --model qwen3:14b
agent_builder agent set builder ollama --model devstral-small-2:24b

# Lighter builder, when 24B does not fit alongside the planner:
agent_builder agent set builder ollama --model qwen2.5-coder:14b
```

Preferences are stored in `~/.config/agent_builder/config.yaml` and apply to every project unless
overridden per repo.

Note that **Cursor uses its own model ids**, not Anthropic's: `composer-2.5`,
`claude-sonnet-5-thinking-high`, `auto`, and so on — plain `claude-sonnet-5` is not one of
them. `auto` is Cursor's default and lets it pick per request. **Ollama** uses the tag
exactly as `ollama list` shows it (`qwen3:14b`, `qwen2.5-coder:14b`,
`devstral-small-2:24b`, …). The catalog lists documented defaults and suggested `num_ctx`
values; with `model_source: live` any pulled tag is accepted. For hosted providers the
catalog is curated by hand, so `agent_builder agent models --live` compares it against the installed
CLI (`cursor-agent --list-models`, `GET /api/tags` for Ollama) and exits non-zero on drift.

**OpenCode Go fallbacks.** By default, `agent_builder agent models opencode` shows the curated Go
fallback profile, not every Zen/free catalog entry. The visible Go list is:
`opencode-go/glm-5.3`, `opencode-go/glm-5.2`, `opencode-go/glm-5.3-flash`, and
`opencode-go/minimax-m3`. Use `--all` when you only want to inspect the broader catalog.
agent_builder never substitutes an `opencode/*` model for an `opencode-go/*` fallback silently.

Fallbacks are ordered per role and used only when routing is enabled for that route and a
provider reports a confirmed quota exhaustion. Manual controls are local:

```bash
agent_builder agent status
agent_builder agent fallback list
agent_builder agent switch builder --to fallback --index 1
agent_builder agent pin builder
agent_builder agent unpin builder
```

`switch` changes the configured active target for subsequent coordinated calls.
`pin`/`unpin` persist a preference; the current coordinator does not enforce that flag.
Use `automatic: false` on the role to prohibit automatic switching. See the
[complete fallback example](#b-assign-the-primary-and-fallback-agents-per-project) for YAML,
project-scoped commands and current quota-monitoring limits.

**Which local model for which role.** The catalog documents three tags; the roles differ in
what they need, so they are not interchangeable:

| Tag | Size | Role | Why |
|---|---|---|---|
| `qwen3:14b` | 9.3 GB | planner | Reasoning-oriented; `effort` maps to Ollama's `think`, which the planner waves benefit from and the builder does not. |
| `devstral-small-2:24b` | 15 GB | builder | Trained for agentic coding, so it is the most reliable of the three at multi-step tool calling — the thing agent_builder's in-process loop leans on hardest. |
| `qwen2.5-coder:14b` | 9.0 GB | builder (lighter) | Strong code model at 40% less memory than the 24B. Pick it when the planner and builder must be resident at once, or when the 24B swaps on your machine. Expect weaker tool-call discipline than `devstral`; it is a memory trade, not a free win. |

All three are catalogued with `num_ctx: 32768`. That is a deliberate ceiling, not each
model's maximum: the wave budget (`max_prompt_tokens: 120000`) assumes a hosted context
window, and a local KV cache that large is what turns a 15 GB model into a swapping one.
Raise it per model in `control-plane/providers/catalog.yaml` if you have the RAM.

#### Per-project models

To use different agents in one repository, set them with `--scope repo` from inside it:

```bash
cd /path/to/your/project
agent_builder agent set planner claude --model claude-opus-5 --scope repo
agent_builder agent show                # the `origin` column shows repo / global / default
```

Resolution order, highest first:

| Origin | Where |
|---|---|
| `flag` | a `--provider` / `--model` flag on the command being run |
| `repo` | `<project>/.ai/local/agents.yaml` |
| `global` | `~/.config/agent_builder/config.yaml` |
| `default` | the provider catalog |

Note that `.ai/local/` is gitignored, so a repo-scoped choice is **yours on this machine**
— it does not travel with the repository. There is currently no committed, team-wide way to
pin models for a project; each person runs the `--scope repo` command in their own clone.

### 4. `agent_builder init` — set up the repository

```bash
cd /path/to/your/project
agent_builder init
```

It writes `.ai/manifest.yaml`, composed profile bundles, provider adapters (`CLAUDE.md`,
`AGENTS.md`, `.cursor/rules/*.mdc`), and adds all generated paths to `.gitignore`. Run it
again after updating agent_builder — it only rewrites what changed (`Already up to date` when nothing
moved).

**Variants**

| Flag | Effect |
|---|---|
| `--yes` | non-interactive: no questions at all (CI, scripts) |
| `--no-gitignore` | do not touch `.gitignore`; you manage ignore rules yourself |
| `--refresh-context` | regenerate `.ai/context/project.md`, discarding your edits |
| `--gitflow` / `--no-gitflow` | decide the branching model outright instead of being asked |
| `--main-branch` / `--develop-branch` | name the base branches outright |
| `--on-done pr` / `--on-done merge` | git flow: after `agent_builder done`, open a PR to the base branch, or merge into it |

#### The branching model is decided here, once

There are two, and you pick between them the first time you initialize a repository:

```
Git flow
  Found `main`, `develop` in this repository (local and remote).

  1. Git flow — each task opens its own branch off `develop`
  2. No git flow — each task is worked on the current branch (`master`)

  Which one? [1]:
  Main branch [main]:
  Development branch [develop]:

  When `agent_builder done` finishes:
  1. Open a pull request to `develop`
  2. Merge directly into `develop`

  Which one? [1]:
```

agent_builder reads the real branches first — local **and** remote — so `main`/`master` and
`develop`/`development`/`dev` come pre-filled and you usually just press Enter. It only
really asks when the repository is ambiguous (both `main` and `master` exist) or has neither.

**After that, nothing ever asks again.** `agent_builder work` opens the task's branch by itself
and says so in one line:

```
Git flow: created `feature/IP-116-corrige-el-overflow` from `develop`.
```

If you pick git flow, a follow-up question decides what `agent_builder done` does afterwards: open
a pull request to the base branch (`pr`, the default) or merge into it (`merge`). Re-run
`agent_builder init --on-done merge` (or `pr`) to change that later without re-answering the rest.

With option 2 it says nothing and works on the branch you are standing on. To change your
mind, re-run `agent_builder init` with the flags, or edit the config:

```bash
agent_builder branch config          # show it, and the path to the file
agent_builder branch reviewer add octocat acme/mobile-reviewers
agent_builder branch reviewer list
agent_builder branch reviewer remove octocat
```

When git flow closes a task with `on_done: pr`, agent_builder can request review from GitHub
users or organization teams you configure locally. GitHub sends notifications according
to each reviewer's settings; agent_builder does not send email. Reviewers need access to the
repository, and your authenticated `gh` identity must be allowed to request review.

```yaml
# .ai/local/git.yaml
schema_version: 2
flow: gitflow               # or current-branch
main_branch: main
develop_branch: develop
base_branch: develop        # new branches start here
on_done: pr                 # git flow: `pr` or `merge` after `agent_builder done`
reviewers:
  - octocat
  - acme/mobile-reviewers
```

The reviewer list applies when agent_builder opens or reuses a pull request during `agent_builder done`
or a Jira cycle, and again after an automated review-repair pass pushes corrections.
Changing reviewers does not retroactively update a PR that is already waiting for
approval; the new list applies on the next open, resume, or repair completion.

Non-interactive (`agent_builder init --yes`, CI) never blocks: git flow goes on when the repository
already has a development branch, off otherwise.

#### What `start` puts in your project

| Path | Contents |
|---|---|
| `.ai/manifest.yaml` | active profiles, their roots, detection evidence |
| `.ai/generated/profiles/<id>/references.md` | the profile's references, concatenated parent-first with the declaring profile noted |
| `.ai/generated/profiles/<id>/profile.md` | commands, rules, inheritance chain, validation requirements |
| `.ai/context/project.md` | project facts injected into every prompt — **yours to edit** |
| `CLAUDE.md`, `AGENTS.md` | adapters listing active profiles and authority order |
| `.cursor/rules/NN-<id>.mdc` | one Cursor rule per profile, with `globs` scoped to that profile's roots |

`.ai/manifest.yaml` is regenerable output: `agent_builder init` writes it and adds it to `.gitignore`
with the rest of the generated tree (`.ai/local/`, `.ai/cache/`, `.ai/generated/`,
`.ai/context/`, `.ai/mcp.yaml`). [`history/sessions.jsonl`](#8-session-history) is the file
that is deliberately committed — the durable record `agent_builder session log` writes to.
`project.md` is gitignored with `.ai/context/`; `start` still seeds it and then **never
overwrites it**, because it is the place to add what only you know. See
[What `agent_builder init` writes](#2-what-agent_builder-start-puts-in-your-project) for why it is deliberately
small.

### 5. Start a task

```bash
agent_builder work "fix the overflow on the profile screen"
```

**Variants**

| Command | What it does |
|---|---|
| `agent_builder work "<prompt>"` | start from free-form text |
| `agent_builder work PROJ-123` | start from a Jira issue and fetch its body — see [MCP servers](#mcp-servers-jira) |
| `agent_builder work PROJ-123 --no-fetch` | start from the key alone, no provider call |
| `agent_builder work "…" --scope packages/api` | limit which packages drive active profiles |
| `agent_builder work fetch` | re-fetch the current task's issue after it changed in Jira |
| `agent_builder work answer "<text>"` | add context, or answer a blocked agent |
| `agent_builder work show` | status, per-wave timings, tokens |
| `agent_builder work abort` | throw the task away; clears the task's `.ai/context/` files while source files it wrote stay on disk |

`--scope` matters on a monorepo: a task that only touches the API package does not pull in
the Flutter profile bundles, and the prompt gets smaller.

### Ask the planner (`agent_builder ask`)

Use this when you have a question about the project and do **not** want to start a task
yet. Each turn goes to the **planner** (read-only — no file writes). The reply prints on
stdout; progress goes to stderr like `agent_builder work`.

```bash
agent_builder ask "how does profile detection work?"
agent_builder ask "and which manifest roots does packages/api use?"   # continues the conversation
agent_builder ask --clear                                             # wipe the local conversation
agent_builder ask --work                                              # start agent_builder work from the chat
```

The conversation is stored in `.ai/local/ask.json` (gitignored). Python injects project
facts, the repo map, and related session history before the planner runs; follow-up turns
resume the provider session when possible so the prompt stays small. Use `--file` or
`--stdin` for long questions, same as `agent_builder work`.

If a task is already open, `agent_builder ask --work` refuses — run `agent_builder work abort` first, or use
`agent_builder work answer` to inject context into the active task instead.

### 6. Run the waves

```bash
agent_builder work
```

### Local skills (`agent_builder skill`)

Project skills live in a personal catalog at `.ai/skills.yaml` (gitignored like
`.ai/manifest.yaml`). Register a skill once per profile namespace, then run it
any time — independent of waves and `agent_builder work`.

```bash
# Register (namespace required)
agent_builder skill --backend --path .cursor/skills/deploy_staging_services --deploy
agent_builder skill --backend deploy_staging_services --deploy

# List
agent_builder skill --backend
agent_builder skill

# Run (profile flag required when the same shortcut exists on multiple namespaces)
agent_builder skill --backend --deploy
agent_builder skill --mote_kill                 # when that shortcut is unique

# Remove
agent_builder skill --backend --deploy --remove
```

Extra words after the shortcut are forwarded into the builder prompt
(`agent_builder skill --backend --deploy -- production`). A successful run prints the full
builder report (including concrete names on the `SKILL_OK:` line), not only the
spinner line. `BLOCKED:` exits `2`. This is not a wave — it does not appear in
`agent_builder work list`.

**Variants**

| Command | What it does |
|---|---|
| `agent_builder work list` | the five waves, their status and token usage |
| `agent_builder work` | run the next pending wave, then keep going |
| `agent_builder work --wave understanding` | run one wave by id |
| `agent_builder work --until analysis` | stop after that wave |
| `agent_builder work --yes` | skip the approval gate (unattended runs) |
| `agent_builder work --quiet` | no live progress line (CI, logs) |
| `agent_builder work retry <wave>` | run it again after answering or fixing something |
| `agent_builder work skip <wave>` | mark it skipped and move on |
| `agent_builder work logs <wave>` | the provider output for that wave |

While a wave runs, a live status line reports which agent is working, on which provider and
model, and what it is doing right now:

```
⠹ implementation · builder · cursor/composer-2.5 — writing lib/device_list.dart · 2m14s · 7 tools · 12k tok
implementation · builder · cursor/composer-2.5 — completed (10m12s, 7 tool calls, 2 files written, 13k tokens)
```

`agent_builder work` closes with the total (`All waves completed in 14m35s.`), and `agent_builder work show`
breaks the time down per wave alongside the tokens. The line is drawn on stderr and refreshed
in place, so piping or redirecting stdout is unaffected. Off a TTY it degrades to one plain
line per wave, and `--quiet` turns it off entirely.

#### The approval gate

The three planning waves run unattended, but `agent_builder work` **stops before
`implementation`** — the first wave allowed to touch code outside `.ai/`. It points at the
plan and waits:

```
Paused before `implementation` — the first wave that can change your code.

  Plan: /path/to/your/project/.ai/context/plan.md  (58 lines)

Open it and edit it directly if something is wrong — your changes go
into the builder's prompt. Then:
  agent_builder work plan               print it here
  agent_builder work approve            approve and continue
  agent_builder work answer "..."       add context, then re-run the planning wave
  agent_builder work abort              stop here
```

The plan is plain Markdown at `.ai/context/plan.md`. **Editing it during the pause works**:
prompts are composed when a wave runs, not when the plan was written, so whatever the file
says at `agent_builder work approve` time is what the builder gets. That makes correcting a plan
cheaper than re-running the planning waves.

`agent_builder work approve` records the decision **and continues the run** — one command, not two.
Use `--no-run` to only record it, `--note` to attach a reason, and `agent_builder work plan` to
reprint the plan at any time. The paused run exits with code `2`, distinct from a real
failure (`1`), so scripts can tell "waiting for a human" from "broken".

#### Sending new information to update the plan

Two ways to feed new information into a plan the agent already produced, before you approve
it:

```bash
# Small correction: edit the file yourself, then approve.
$EDITOR .ai/context/plan.md
agent_builder work approve

# Bigger change: hand the agent new context and let it re-plan.
agent_builder work answer "Also handle the offline case; use the repository cache, not a direct API call."
agent_builder work retry analysis
agent_builder work plan          # re-print the updated plan
agent_builder work approve
```

`agent_builder work answer "<text>"` records the text as an **injection** — it does not touch
`plan.md` itself. It becomes part of the prompt the next time a wave runs, so pair it with
`agent_builder work retry <wave>` (usually `analysis`, the wave that writes `plan.md`) to actually
have the agent re-plan with it. Injections accumulate: several `answer` calls followed by one
`retry` sends all of them together, and `--no-retry` records one without triggering a retry
if you want to batch more first.

If a wave is currently **blocked** waiting on you (`Stopped at ... — the agent cannot
proceed.`), `agent_builder work answer "<text>"` retries that exact wave automatically — no separate
`retry` needed.

Editing `.ai/context/plan.md` by hand is cheaper for small corrections, since prompts are
composed at `approve`/run time, not when the plan was written — whatever the file says then
is what the builder gets. Use `answer` + `retry` when the change is big enough that you want
the planner to reason about it again, not just patch text.

#### When something was missed or not fixed

The waves can finish and the profile validation (`test`, `lint`, `verify`) can pass while
the original bug or feature is still wrong — agent_builder does not re-check your manual acceptance
criteria. The work **cycle** (same git branch under git flow, same active session) stays open
until you run `agent_builder done` or `agent_builder work abort`.

If the builder did not finish what you needed:

```bash
agent_builder work answer "Still broken: tapping Save does nothing on the profile screen."
agent_builder work retry implementation
```

`answer` records the text for every wave that runs next; `retry` runs that wave again with
the updated context and whatever is already on the branch. If the **plan** was wrong, edit
`.ai/context/plan.md` before retrying, or re-run planning:

```bash
agent_builder work answer "The fix must go in the repository layer, not the widget."
agent_builder work retry analysis
agent_builder work approve
```

Under git flow, all of this stays on the **same feature branch** until the cycle closes.
Starting another `agent_builder work "<new prompt>"` during an open cycle does not open a new branch —
it continues on the recorded one and starts a fresh task session for the new prompt.

When you are satisfied:

```bash
git diff
agent_builder done
```

`agent_builder done` writes the commits, appends session history, **closes the work cycle**, and
clears the active session so the next `agent_builder work` can open a new branch. It then runs the
post-commit workflow configured at init: push the current branch, or — under git flow —
open a PR to the base branch / merge into it. Each of those steps is printed as it runs.
To drop the task without committing, use `agent_builder work abort` (also closes the cycle, clears
the task's `.ai/context/` files, and leaves your uncommitted source files on disk).

The gate is declarative, not hardcoded. It comes from `requires_approval` in
`control-plane/waves/waves.yaml`, so moving it — or adding a second one — is a data edit:

```yaml
  - id: implementation
    requires_approval: true
    approval_shows: plan.md
```

#### When the agent is blocked

Every wave prompt carries a protocol: if continuing would mean guessing, the agent replies
with one line, `BLOCKED: <question>`, and nothing else. The run stops there:

```
Stopped at `understanding` — the agent cannot proceed.

  What is the change request?

Full response: .ai/local/runs/understanding-01.blocked.md
Answer it, then resume:
  agent_builder work answer "<your answer>"
  agent_builder work retry understanding
```

This exists because the alternative is worse than a crash. Without it a planner that says
"I don't have a task to plan yet" is recorded as **completed**, and the remaining four waves
reason on top of the same gap — a measured run burned 12.7k tokens and 14 minutes that way
and touched two unrelated files.

A blocked wave is not a failure: its status is `blocked`, no `error` is recorded, and the
work is kept. The response is written to `.ai/local/runs/` and deliberately **not** to the
wave's context file — a question is not the artifact the wave produces, and putting
`BLOCKED: …` into `task.md` would feed the gap to every later wave. `agent_builder work` refuses
to move on while a wave is blocked, rather than skipping to the next pending one.

Detection is intentionally narrow, since a false positive halts a healthy run: the protocol
marker, plus two shapes agents produced before the protocol existed. Mentioning an open
question, or the word `UNKNOWN` in passing, does not trigger it.

#### Stopping a run

**Ctrl-C.** It stops the provider that is running, not just agent_builder:

```
⠹ implementation · builder · cursor/composer-2.5 — stopping… · 3m02s · 5 tools · 9k tok

Stopped `implementation`. The provider was terminated and nothing was written.
It is pending again — `agent_builder work` starts it from the top.
```

The wave goes back to **`pending`**, not `failed`: a wave writes its output only after the
full response arrives, so an interrupted one simply never started. `agent_builder work` picks it
up again, and the session lock is released, so nothing is left stuck. The exit code is `130`,
the usual one for "interrupted".

A **second Ctrl-C exits immediately**, even if the provider refuses to die — you are never
trapped waiting for it.

This is polled by the loop reading the provider's output, which is where a run spends
essentially all its time. A provider that streams nothing at all is just as cancellable: its
output is read on a separate thread, so neither the cancel nor the idle timeout can be
blocked by a silent CLI. `agent_builder work` on a Jira issue is interruptible the same way.

### 7. Close the task

**No wave ever runs `git`.** The guardrails block `checkout -b`, `commit` and `push` for the
agents, and leave them read-only (`status`, `diff`, `log`). Branching is automatic and
committing waits for you — the run ends with the changes in your worktree and the decision
to keep them still yours.

```bash
git diff
agent_builder done
```

**Variants**

| Command | What it does |
|---|---|
| `agent_builder done` | show the commits, then confirm |
| `agent_builder done --dry-run` | show them and stop |
| `agent_builder done "subject" --type fix` | set the subject and type by hand |
| `agent_builder done --single` | one commit instead of two |
| `agent_builder done --ticket IP-9` / `--no-ticket` | override or drop the issue key |

It prints exactly what it is about to write — messages **and** the files in each commit —
and writes nothing until you answer `y`:

```
On branch feature/IP-116-add-the-commit-flow:

  Commit 1 (plan)
    docs: IP-116 - plan — add the commit flow
      .ai/context/plan.md
      .ai/context/decisions.md

  Commit 2 (code)
    feat: IP-116 - add the commit flow
      cli/src/agent_builder/git/commit.py
      tests/test_git_commit.py

Commit this? [y/N]:
```

**The plan gets its own commit, first.** It is the record of *why* the code changed;
keeping it in a separate `docs:` commit means a reviewer can read the intent without digging
it out of the diff. `--single` collapses both into one.

Message format — type, the issue key when there is one, then the subject:

```
feat: IP-116 - add the commit flow
fix: header overflow                  # no ticket: nothing is prefixed
docs: IP-200 - jira guide
```

The types are `feat`, `fix` and `docs`, and nothing else. In ticket mode the key comes from
the task, so you never retype it. When there is no ticket **no placeholder is invented** — an
issue key that does not exist is worse than no key at all.

**Subject, ticket and type come from the plan, not the prompt.** Once the `analysis` wave
has written `.ai/context/plan.md` with its `title`/`ticket`/`type`/`summary` block, that is
what `agent_builder done` uses — the raw text you typed into `agent_builder work` only ever expressed intent.
Precedence, each level falling back to the next when unset: explicit CLI argument/flag (the
positional subject, `--ticket`, `--type`) → the plan's metadata → the active task's raw
title/ticket (only when there is no plan yet, e.g. `agent_builder done` run without going through the
waves). The plan's `summary` and confirmed decisions (`.ai/context/decisions.md`) also become
the session-history `summary`/`decisions` on the auto-logged entry, instead of always being
empty.

Two things never reach a commit: `.ai/local/`, `.ai/cache/` and `.ai/generated/` (regenerable
output, gitignored), and whatever you happened to have staged for an unrelated reason — agent_builder
resets the index and stages each commit's files explicitly.

#### Starting the branch by hand

`agent_builder work` does this for you under git flow. The command stays for the times you want
a branch before starting the pipeline, or a different name than the one derived from the task:

```bash
agent_builder branch start                    # name and type come from the active task
agent_builder branch start "add the loader" --type feat
agent_builder branch start --base develop     # skip the base-branch question
agent_builder branch base                     # just show what it would branch from
```

The name and type follow the same precedence as `agent_builder done`: explicit argument/`--type` →
the plan's `title`/`type`/`ticket` (once `.ai/context/plan.md` has been written) → the raw
task title/ticket as a last resort. Names follow git flow, and carry the Jira key when the
task has one:

```
feature/IP-116-add-the-commit-flow
fix/overflow-en-el-header            # no ticket: no key in the name
docs/IP-200-jira-guide
```

**The base branch comes from the config**, the one `agent_builder init` wrote. Only when a repository
was never configured does `branch start` fall back to reading the branches itself:

1. If you are **on** `develop` / `main` / `master`, that is the base.
2. If exactly one of those exists in the repo, that is the base.
3. Otherwise — several conventions coexist, or none does and you are on a feature branch —
   it asks, offering the current branch and each convention it found.

The answer is written to the same config, so it is asked once. Off a TTY (CI) it does not
guess: it exits and tells you to pass `--base`.

The automatic branch is opened **once per work cycle** (recorded in
`.ai/local/cycle.json`), right before the first wave runs, and it never moves you
against your will: if the name is taken, if the base branch is gone, or if
you have wandered onto another branch, it says so and leaves the run on the
branch you are on. Failing to branch is never a reason to refuse to do the work.

While a cycle is open, every `agent_builder work` stays on that branch — retries,
answers, and even a new `agent_builder work "<prompt>"` — until you close the cycle with
`agent_builder done` or `agent_builder work abort`. The next task after a successful `agent_builder done`
can open a new branch.

#### What agent_builder needs to reach *your* git, per project

Nothing to configure, and no credential to hand over. agent_builder shells out to the `git` binary
**inside that repository**, so the remote, the credential helper, the SSH key, the signing
key and the committer identity are exactly the ones that repo already uses — `git push` from
agent_builder and `git push` from your shell do the same thing. Concretely, per project you need:

| For | Requirement |
|---|---|
| automatic branching, `agent_builder branch start`, `agent_builder done` | a git worktree (`git init` / a clone) and `user.name` + `user.email` set |
| `agent_builder done` (push / merge / PR) | a remote (`git remote add origin <url>`) your git can already authenticate to |
| git-flow `on_done: pr` | the above, plus `gh` installed and `gh auth login` done once |

agent_builder stores no token and reads no credential. `agent_builder doctor` reports the branch, the detected
base branch and whether a remote exists.

### 8. Session history

`agent_builder done` prints a reminder, but logging is a separate, explicit step — a session can be
worth recording before you have anything to commit at all:

```bash
agent_builder session log --title "Add the commit flow" \
  --decision "Two commits: plan first, then code" \
  --commit $(git rev-parse --short HEAD)
```

**Variants**

| Command | What it does |
|---|---|
| `agent_builder session log --title "…"` | append one entry; files/branch are read from git if `--file` is omitted |
| `agent_builder session log --summary "…" --decision "…"` (repeatable) | record the plan and the decisions behind it |
| `agent_builder session list` | the most recent entries |
| `agent_builder session search "<query>"` | full-text search when available, substring match otherwise |
| `agent_builder session show <id>` | the full entry, as JSON |
| `agent_builder session reindex` | rebuild the local search index from the log |

Every entry is one JSON line appended to `.ai/history/sessions.jsonl` — title, summary,
decisions, the files touched, and the commit SHA when there is one. Unlike the rest of `.ai/`,
this file **is meant to be committed**: it is the durable record of what changed and why,
readable by a human or by a future agent looking for context. `agent_builder init` keeps it out of
`.gitignore` on purpose; regenerable `.ai/` output stays ignored.

Search runs against a local index at `.ai/local/history.sqlite3`, rebuilt from the JSONL
whenever it falls behind — safe to delete any time. It uses SQLite's FTS5 extension when the
Python running agent_builder has it compiled in, and falls back to a plain substring search otherwise;
`agent_builder doctor` reports which one is active.

**English only, always.** Since this log is shared and durable, `--title`, `--summary` and
`--decision` must be in English — `agent_builder session log` rejects Spanish-only characters
(`¿¡ñÑ`) so the history stays consistent and searchable regardless of who or what wrote a
given entry. This is a fixed policy, not a per-project setting.

---

## MCP servers (Jira)

Optional. Enable an MCP server per repository and agent_builder declares it and hands it to the right
agent; the **provider CLI owns the login** — agent_builder never stores credentials.

```bash
agent_builder mcp catalog                 # servers agent_builder knows about
agent_builder mcp add atlassian           # enable it here
agent_builder mcp list --role builder     # what one role can actually see
agent_builder mcp remove atlassian
```

`agent_builder mcp add` prints the login command for that server.

### Adding Jira, end to end

Use the [project-local connection walkthrough](#d-connect-atlassian-in-this-projects-terminal).
Registration, provider account login and Atlassian OAuth are separate steps. The current
bundled endpoint is `https://mcp.atlassian.com/v2/mcp?tools=all` over HTTP. Migrating an old
local v1 entry requires registering the new URL and authenticating again; rerun
`agent_builder mcp add atlassian` to refresh agent_builder-generated provider configuration.

For interactive work through Cursor, authenticate that provider separately with
`cursor-agent mcp login atlassian`. Autonomous Jira cycles always use local Claude for
Jira synchronization, regardless of the coding fallback selected.

### Working from a ticket instead of a prompt

Once Jira is connected, an issue key replaces the prompt text and the rest of the pipeline
is identical:

```bash
agent_builder work PROJ-123          # instead of: agent_builder work "fix the overflow"
agent_builder work
```

`task init` fetches the issue and writes it to `.ai/context/ticket.md`, which is injected
into every wave of a ticket task:

```
Task t_47ca41f5c049 initialized in ticket mode.
Fetching PROJ-123…
Wrote /path/to/your/project/.ai/context/ticket.md
```

From there the waves receive the real request — summary, description, acceptance criteria —
not just the key, so `understanding` and `analysis` work exactly as they do from a prompt.

The fetch is one short read-only invocation of the **planner's** provider CLI with the
Atlassian MCP attached — agent_builder still never calls the Atlassian API itself, and the
credentials stay with that CLI. It cannot edit your repository.

If the fetch fails — no server enabled, no access to the issue, provider down — the task is
still created and agent_builder says so rather than continuing quietly:

```
warning: could not fetch PROJ-123 — issue not found
The task is still created. Paste the issue into .ai/context/ticket.md,
or the waves will only receive the key.
```

Writing `.ai/context/ticket.md` by hand is always a valid substitute; the fetch is a
convenience, not a dependency.

### Turning ticket mode on

`agent_builder mcp add atlassian` is enough: with the server enabled, an argument shaped like an
issue key (`IP-116`) is read as a ticket. `--prompt` and `--ticket` force either mode.

To restrict which keys count as tickets, or to use ticket mode without the MCP, declare
them in `.ai/manifest.yaml`:

```yaml
integrations:
  jira:
    enabled: true
    base_url: https://your-site.atlassian.net
    project_keys: [PROJ, INFRA]
```

Those edits survive `agent_builder init` — the manifest keeps its `integrations` block. In
interactive mode, `project_keys` controls ticket classification. In autonomous cycle
mode, it also bounds the Jira search and is required.

### What the agent may do with Jira

For agent waves, the guardrails in `control-plane/guardrails/policies.yaml` allow reading
issues and comments, and forbid commenting and transitioning. The dedicated CLI cycle
synchronizer described below has separate, scoped transition access:

```yaml
jira:
  allow_read: true
  allow_read_comments: true
  allow_comment: false
  allow_transition: false
```

On Claude Code these are **enforced**, not just requested. The catalog lists the exact
read-only tools agent_builder pre-approves, and Claude denies every MCP call that is not on that
list. Granting the server as a whole (`mcp__atlassian`) would have pulled in
`createJiraIssue`, `editJiraIssue`, `addCommentToJiraIssue` and `transitionJiraIssue`, so
the entries are enumerated one by one and a test fails if a write tool ever appears among
them.

The allowlist is also what makes MCP work at all: in `--print` mode Claude denies every
MCP call unless the tool is named, which is why an agent with the server attached but no
allowlist reports that it "was not granted Jira access".

On Cursor there is no equivalent per-run restriction, so there the guardrails remain
policy and the Atlassian account's own permissions are the real boundary.

### Per-role gating, and where it is real

The catalog declares which agent roles may use each server. Atlassian is `planner` only:
reading issues belongs to understanding and planning, not to the wave that writes code.

How well that is enforced differs by provider, and the difference is worth knowing:

| Provider | Mechanism | Gating |
|---|---|---|
| Claude Code | `--mcp-config <file>` per invocation, plus `--strict-mcp-config` | **Enforced** — each wave gets a config containing only its role's servers, and globally registered servers are ignored |
| Cursor | reads `.cursor/mcp.json` for the whole repository | **Declarative only** — there is no per-run override, so a builder wave on Cursor can still reach an enabled server |
| Ollama | not supported in v1 | MCP is not bridged into the in-process tool loop |

So a planner-only server is genuinely unreachable from the builder when the builder runs on
Claude Code, and is only a convention when it runs on Cursor. Treat the catalog's `roles`
as a real boundary on Claude and as documentation on Cursor. Ollama waves never reach MCP
servers.

Enablement lives in `.ai/mcp.yaml` and, for Cursor, `.cursor/mcp.json`. Both are gitignored
— `.cursor/mcp.json` because a server entry may carry `headers` with a token — so enabling a
server is per-machine, like authentication itself.

---

## Maintenance

### Updating

New versions land on `master`. Update **in your clone** (`~/tools/agent_builder`), never inside the
projects you work on.

```bash
~/tools/agent_builder/scripts/install.sh update
```

Or, if the clone is gone or broken, from the network again:

```bash
curl -fsSL https://raw.githubusercontent.com/rendondeveloper/agent_builder/master/scripts/install.sh | bash -s update
```

The updater does a `git reset --hard origin/master` in the clone. That is intentional: the
clone is a distribution copy, not a place to edit — local changes there are discarded. Your
own projects are untouched.

### After updating — refresh your projects

Read `CHANGELOG.md` first. Two versions move independently:

| Version | Command | What it tracks |
|---|---|---|
| CLI | `agent_builder --version` | Python code, commands, runner |
| Control plane | `cat control-plane/VERSION` | Profiles, waves, guardrails, templates |

If the control plane version changed, regenerate guidance in each project:

```bash
cd /path/to/your/project
agent_builder init --yes          # idempotent — rewrites only what changed
```

Or, if you only need to refresh detection:

```bash
agent_builder profile detect
```

### Full reset (if something still looks wrong)

Rebuild the agent_builder environment from scratch:

```bash
rm -rf ~/tools/agent_builder/.venv
~/tools/agent_builder/scripts/install.sh update
```

The installer rebuilds the virtualenv when it is missing.

In a project where generated output looks stale:

```bash
cd /path/to/your/project
rm -rf .ai/generated .ai/cache
agent_builder init --yes
```

Do not delete `.ai/manifest.yaml` by hand — rerun `agent_builder init` to regenerate it. Local
profiles under `.ai/profiles/` are also regenerable from the packs you installed.

### Uninstall

```bash
~/tools/agent_builder/scripts/install.sh uninstall
```

That removes the clone and its venv, the `agent_builder` shim, `~/.config/agent_builder` (agent preferences),
`~/.local/share/agent_builder` (installed profile packs), and the `PATH` line it added. The `.ai/`
directories in your projects are left alone.

Publishing a new version (maintainers only): [RELEASING.md](RELEASING.md).

### Why not `pipx install`

`pipx install ./cli` and
`pipx install "git+https://github.com/rendondeveloper/agent_builder.git#subdirectory=cli"` both
install the CLI but produce a **broken runtime**. `control-plane/` lives outside `cli/`, so
no Python build backend can bundle it into the wheel; `control_plane_root()` then resolves
to a path that does not exist and every command that needs profiles, waves, roles,
guardrails, or the provider catalog comes up empty.

Packaged installs will be supported once `agent_builder sync` lands (see [Status](#status)).

---

## How it works

### Objective

agent_builder exists to give coding agents **the right guidance at the right moment**, while keeping
prompts as small as possible.

The guiding principle:

> **Python resolves what has a single verifiable answer** — which files exist, which profile
> owns a path, which command runs where, whether a test passed.
> **The model decides what depends on the concrete problem** — what is relevant, how to
> design the solution.

Concretely, agent_builder:

1. **Detects** the technologies in your repository and maps them to **profiles** (YAML +
   Markdown packs — no Python per technology).
2. **Composes** a prompt per pipeline step (**wave**) from guardrails, profile references,
   project context, and task state — filtering and budgeting what goes in so the model is
   not flooded with guidance it does not need yet.
3. **Runs** the configured provider — as a subprocess for hosted CLIs (`claude`,
   `cursor-agent`), or in-process over HTTP for Ollama — with real permission restrictions
   and per-profile validation after implementation.
4. **Persists** everything on disk — prompts, outputs, token counts — so every step is
   inspectable and the planner → builder handoff is a file, not a conversation thread.

### Concepts

| Concept | What it is |
|---|---|
| **Profile** | A technology pack: detection rules, shell commands, coding references, boolean rules. |
| **Agent** | One of two roles — `planner` or `builder` — each mapped to a `(provider, model)` pair. |
| **Wave** | One of five sequential pipeline steps, from understanding through documentation. |
| **Task** | A unit of work started with `agent_builder work`, tracked in `.ai/local/session.json`. |

### Where agent_builder lives

| | Location | Committed? |
|---|---|---|
| The CLI and control plane | your clone, e.g. `~/tools/agent_builder` | separate repo |
| Agent preferences (provider, model, effort) | `~/.config/agent_builder/config.yaml` | no — global to you |
| Installed profile packs | `~/.local/share/agent_builder/packs/` | no |
| Per-repo state | `<your project>/.ai/` | partly — see below |

Inside a project you work on, **the regenerable output agent_builder writes is not committed**.
`agent_builder init` adds it to that project's `.gitignore` for you:

```gitignore
# agent_builder — generated, do not commit
.ai/local/
.ai/cache/
.ai/generated/
.ai/context/
.ai/manifest.yaml
.ai/mcp.yaml
.ai/profiles/
CLAUDE.md
AGENTS.md
.cursor/rules/
.cursor/mcp.json
```

So a teammate cloning your project sees none of the generated adapters, the local index, or
the detected-profile manifest; they run `agent_builder init` once and get their own.
`.ai/history/sessions.jsonl` is deliberately **not** in that list (see
[Session history](#8-session-history)) because it is meant to be a durable, shared record.

This includes `.ai/profiles/`, which lives under the gitignored side. Profiles you write
there are local to your working copy and do not travel with the project — to share a profile
with your team, publish it as a profile pack and install it with `agent_builder profile add`.

Nothing from agent_builder's own dependency tree is installed into your project, and your project
needs no Python.

### The pipeline

agent_builder never talks to a hosted LLM API. For Claude Code and Cursor it drives the **CLI you
already have installed and pay for** as a subprocess: it composes a prompt on disk, pipes
it into the CLI's stdin, and parses the CLI's structured stdout back into normalized events.
For Ollama it calls your local daemon directly and runs agent_builder's own tool loop on top of
`POST /api/chat`. Your subscription (or your GPU), your models, your machine.

```mermaid
flowchart TD
    A["agent_builder work"] --> B["Session<br/>.ai/local/session.json"]
    B --> C["Resolve agent<br/>planner or builder → provider + model"]
    C --> D["Compose prompt<br/>filter refs by wave · apply budget · repo map"]
    R["Role"] --> D
    G["Guardrails"] --> D
    M["Repository map"] --> D
    P["Profile bundles<br/>references + rules"] --> D
    X["Context<br/>.ai/context/*.md"] --> D
    T["Wave instruction"] --> D
    D --> E["Write prompt to disk<br/>.ai/local/runs/&lt;wave&gt;-NN.prompt.md"]
    E --> F["Run provider"]
    F --> H["CLI subprocess<br/>or Ollama HTTP loop"]
    H --> I2["stream-json / NDJSON"]
    I2 --> I["Parse → StreamEvents"]
    I --> J["Write wave output<br/>task.md, plan.md, …"]
    J --> K{"validation<br/>required?"}
    K -->|yes| L["Run test/lint per profile root"]
    K -->|no| N["Mark completed"]
    L -->|failed| D
    L -->|passed| N
```

#### End-to-end flow

```
your project/          ~/tools/agent_builder/              provider
─────────────          ─────────────              ────────
agent_builder init         →    detect + control-plane  →  (no model yet)
agent_builder work        →    session.json
agent_builder work         →    compose prompt        →    claude / cursor-agent / ollama
                       write prompt.md            ↓
                       parse events         ←    stream-json or NDJSON
                       write plan.md
                       run dart test / flutter test
```

### 1. Profiles decide which guidance applies where

A **profile** is a data package for one technology: detection rules, shell commands,
coding references, and boolean rules. `agent_builder init` runs detection over the repository and
records the result in `.ai/manifest.yaml`, mapping each profile to the paths it owns:

```yaml
profiles:
  - id: backend-dart
    roots: ["packages/api/**", "packages/shared/**"]
  - id: mobile-flutter
    roots: ["packages/app_mobile/**"]
```

Several profiles can be active at once, and a file can match more than one — all matches
apply, deliberately. Profiles inherit through `extends` (max 3 levels): `mobile-flutter`
extends `_dart-core`, so it gets the shared Dart guidance plus its own delta. References
concatenate parent-first; commands and rules merge with the child winning.

Adding a technology is a directory of YAML and Markdown. No Python. Detection is written
in a small declarative DSL — 14 leaf predicates (`file_exists`, `yaml_any_key`,
`file_contains`, …) plus `all` / `any` / `not`:

```yaml
detect:
  - when:
      all:
        - file_exists: "pubspec.yaml"
        - yaml_absent: { file: "pubspec.yaml", path: "dependencies.flutter" }
    confidence: high
    evidence: "pubspec.yaml with no Flutter SDK dependency"
```

### 2. What `agent_builder init` puts in your project

The table is in [step 4](#what-start-puts-in-your-project). What deserves explaining is
`project.md`, the one file `start` seeds and then never overwrites: it holds the facts it can
verify — stack and SDK, platforms, key dependencies, entry point and source directories (or,
for a workspace, its member packages) — and leaves the rest to you.

It is deliberately small (capped at ~400 tokens) and deliberately factual. Interpretation —
what the domain is, what each file does — is left out: it ages badly, nobody updates it, and
the agent reads the code anyway. The generated block for a real single-package Flutter app
costs about 70 tokens:

```markdown
## Summary
ReaderGps — single Flutter project, Dart SDK ^3.9.2.
Platforms: linux, macos, web, windows.

## Key dependencies
flutter_libserialport, permission_handler, device_info_plus

## Source layout
- `lib/main.dart` — entry point
- `lib/`: models, services, widgets
- `test/` — tests
```

It is injected into **all five waves** rather than filtered per wave. That is on purpose:
measured on a real run, the planner waves share a ~2.070-token prompt prefix and the builder
waves share ~1.588, and `project.md` sits inside both. Varying it per wave would break that
shared prefix — costing more in lost prompt caching than the omitted text would save. If it
ever grows past its budget, the right move is to split it into tagged references and reuse
the existing `reference_tags` filtering, not to invent a second mechanism.

### 3. A task moves through five waves

`agent_builder work "<prompt or ticket>"` creates `.ai/local/session.json`, holding the task,
the active profiles, and per-wave state (`pending`, `running`, `completed`, `failed`,
`skipped`, `awaiting_input`). The waves are **data**, declared in
`control-plane/waves/waves.yaml`:

| # | Wave | Agent | Edits | Writes |
|---|---|---|---|---|
| 1 | `understanding` | planner | no | `.ai/context/task.md` |
| 2 | `analysis` | planner | no | `.ai/context/plan.md` |
| 3 | `documentation-init` | planner | `.ai/**` | `current.md`, `decisions.md` |
| 4 | `implementation` | builder | `**` | your code — validation **required** |
| 5 | `documentation-final` | builder | `.ai/**` | `milestones.md` |

Each wave declares `requires`, so `agent_builder work --wave analysis` fails if `understanding` is not
completed (override with `--force`). A machine-wide lock keyed on pid ensures one wave at a
time; a stale lock left by a dead process is cleared automatically.

The **planner → builder handoff is a file**: the planner writes `plan.md`, and the builder's
prompt includes it verbatim. The two roles can run on different providers — plan with
Claude Opus, implement with Cursor — because the contract between them is on disk, not in a
conversation.

### 4. How the prompt is composed

`waves/prompts.py` assembles one string in a **fixed order**. Nothing is hidden — the exact
text sent is written to `.ai/local/runs/<wave>-NN.prompt.md` on every run, including
retries. Token usage per section is tracked internally for budgeting decisions.

| # | Section | Source |
|---|---|---|
| 1 | Role | `control-plane/agents/roles.yaml` |
| 2 | Guardrails | `control-plane/guardrails/*` (+ `reasoning-limits.md` on `implementation` only) |
| 3 | Project context | `.ai/context/project.md` |
| 4 | Repository map | precomputed from `manifest.yaml` — packages, profiles, test/lint commands |
| 5 | Profile bundles | references (filtered) + boolean rules, per active profile |
| 6 | Task context | `.ai/context/task.md` (+ `ticket.md` in ticket mode) |
| 7 | Previous wave output | `plan.md` on `implementation` and `documentation-final` |
| 8 | Validation error | injected on retry with the failing command's real output |
| 9 | Injections | anything added with `agent_builder work answer "<text>"` |
| 10 | Wave instruction | `control-plane/waves/prompts/<wave>.md.j2` |
| 11 | Output format | fixed footer |
| 12 | Context budget | only when references were dropped to fit the budget |

**Reference filtering.** Each reference file carries tags (`coding`, `testing`,
`architecture`, …). Each wave declares which tags it wants via `reference_tags` in
`waves.yaml`. The `understanding` wave requests `[coding, monorepo]`; `implementation`
requests `[coding, testing, validation, api, data, web, accessibility]`. Waves with
`reference_tags: []` inject rules but no reference files.

**Context budget.** When the composed prompt would exceed `budget.max_prompt_tokens`
(default 120 000, overridable in `~/.config/agent_builder/config.yaml` → `preferences.max_prompt_tokens`),
whole reference files are dropped tag-by-tag following `budget.drop_order`. A
`## Context budget` footer lists what was omitted. Guardrails are never truncated.

**Task scope.** `agent_builder work --scope packages/api` limits which manifest roots drive
profile resolution, so a task that only touches the API package does not pull in Flutter
profile bundles.

Measured on `tests/fixtures/repos/melos_mono` with one active profile (`backend-dart`):

| Metric | Before optimization | After |
|---|---|---|
| Tokens per task (5 waves) | ~14 834 | ~12 655 (~15% lower) |
| `understanding` wave | ~2 958 | ~2 482 (~16% lower) |

Guardrails are plain Markdown in the control plane — edit them and the next `agent_builder work`
picks up the change with no reinstall.

### 5. How Python talks to providers

`providers/runner.py` is provider-agnostic. High-level operations route through
`execution/coordinator.py`, which chooses the active role target and eligible fallbacks.
The final provider invocation still goes through `call_provider`, which picks one of two
execution modes:

**Subprocess (Claude Code, Cursor, OpenCode).** The adapter builds an argv; the runner
spawns it with `subprocess.Popen`, writes the prompt to **stdin** (never as an argument —
prompts are tens of kilobytes), and reads stdout line by line:

```python
cmd = adapter.build_command(req)          # provider-specific argv
process = subprocess.Popen(cmd, stdin=PIPE, stdout=PIPE, stderr=PIPE, cwd=req.cwd)
process.stdin.write(req.prompt); process.stdin.close()
for line in process.stdout:               # streamed, not buffered to completion
    events = adapter.parse_stream_line(line, state)
```

`providers/claude.py` builds:

```
claude --print --output-format stream-json --model <model>
       --permission-mode <mode> --verbose --include-partial-messages
       --add-dir <repo> [--effort low|medium|max]
```

`providers/cursor.py` builds the `cursor-agent --print --output-format stream-json`
equivalent.

**In-process (Ollama).** The adapter implements `run()` instead. agent_builder calls
`POST /api/chat` on the local daemon, streams NDJSON chunks, and executes tools itself
(`read_file`, `write_file`, `grep`, `run_command`, …) with path confinement and
`edit_scope` enforcement. There is no subprocess and no `ollama run` REPL — tool calling
lives entirely in agent_builder. `num_ctx` is sent explicitly per model so Ollama does not silently
truncate long prompts.

Both modes translate into the **same eight events** — `TextDelta`, `ToolCallStart`,
`ToolCallEnd`, `FileRead`, `FileWrite`, `UsageUpdate`, `TurnEnd`, `ProviderError`. The
wave runner only ever sees those, so there is no `if provider == "claude"` anywhere outside
`providers/`. Adding a provider is a new adapter module plus a catalog entry; the registry
also discovers third-party adapters through the `agent_builder.providers` entry point group.

The subprocess runner supervises the child while it works:

- **stderr on a separate thread**, so a chatty CLI cannot deadlock the pipe
- **idle timeout** (default 180s without a line) kills the process
- **stuck warning** at 90s of silence
- **reasoning guardrails** — optional caps on tool calls and files read; exceeding one kills
  the run and reports `cancel_reason`
- malformed or non-JSON lines return `[]` rather than raising, so a stray banner cannot
  crash a wave

Tokens, tool-call counts, and the files read and written are accumulated from the events and
persisted to the session.

### 6. Permissions

The wave's `allow_edits` becomes a real restriction, not a polite request in the prompt.
How that is enforced depends on the provider:

| `allow_edits` | Claude Code invocation |
|---|---|
| `false` (planner waves) | `--permission-mode default --disallowed-tools Edit Write NotebookEdit` |
| `true` | `--permission-mode bypassPermissions` |
| `true` with an explicit tool allowlist | `--permission-mode acceptEdits --allowed-tools …` |

On **Ollama**, agent_builder registers write and shell tools only when `allow_edits` is true, and
checks each write path against the wave's `edit_scope` (e.g. `.ai/**` on documentation
waves). Reads are confined to the repository root.

So the planner **cannot** modify your code even if the model decides to try — on Claude
that is a CLI flag; on Ollama it is simply absent from the tool list.

### 7. Validation is per profile, never global

After `implementation`, agent_builder builds a validation plan:

1. take the session's active profiles, or resolve them from the touched paths against the
   manifest `roots`
2. expand through the manifest's `dependencies` — touching `packages/shared/**` can require
   validating every profile that consumes it
3. take each profile's `validation.required_commands` and resolve the actual command
   (profile → `command_overrides` → manifest overrides)
4. when the wave's `repair_loop.scope` is `changed` (the default on `implementation`),
   **lint** and **verify**'s lint half still run package-wide; **test** runs only on test
   files changed in this cycle (vs the cycle's `base_branch` merge-base, plus uncommitted
   and untracked files) and on paths listed in the plan's `affected_files.tests`. Profiles
   may declare `validation.scoped_commands` with a `{test_files}` placeholder for this.
   With no tests in scope and no declared test files, the test step is skipped.
5. deduplicate by `(cwd, command)` and order lint before test before verify before build

Each command runs **in its own profile's root**. This is the point: `flutter test` in a pure
Dart package fails, so the test command is resolved per profile and never assumed globally.

The `implementation` wave then runs a **validate → repair** loop until every step passes,
you interrupt with Ctrl-C / `agent_builder work abort`, or the wave hits **`repair_loop.max_rounds`**
(currently **5** in `waves.yaml`). A profile may override the cap with
`validation.retry_limit`. On failure only the failing profile is re-validated; the
builder gets the command output (full logs under `.ai/local/validation/`) and must fix
the code — not weaken tests. Terminal progress shows phases (`testing`, `repairing`,
`passed`) and `agent_builder work list` records `validation: repairing (round N)` while a wave runs.

### 8. Everything is auditable

| File | What it tells you |
|---|---|
| `.ai/local/runs/<wave>-NN.prompt.md` | the exact prompt sent, including on each retry |
| `.ai/local/session.json` | per-wave status, agent, provider, model, tokens, tool calls |
| `.ai/context/*.md` | the artifacts the waves produced |
| `.ai/generated/profiles/` | the guidance that was in play, with each piece attributed |

### Token usage

Token counts come from the provider's own `UsageUpdate` events and are accumulated per
wave — including across validation retries, which invoke the provider more than once.

```
$ agent_builder work list
1. understanding	completed	planner (claude/claude-opus-5)	18.4k tokens
2. analysis	completed	planner (claude/claude-opus-5)	22.0k tokens
3. documentation-init	pending	planner (claude/claude-opus-5)

total: 40.4k tokens

$ agent_builder work show
tokens: 40.4k
  input:  36.0k
  output: 4.0k
  cached: 20.0k (read from cache)
tool calls: 43
provider calls: 2
```

agent_builder does **not** report cost, and cannot report how much of your subscription quota is
left. Neither `claude` nor `cursor-agent` exposes quota or usage limits in a scriptable
way — Claude Code shows it only inside the interactive TUI, and `cursor-agent about`
reports the subscription tier but no consumption. Token counts are the honest ceiling of
what agent_builder can tell you from headless invocations.

### Known gaps

Being honest about what the code does not yet do:

- **`edit_scope` is only enforced on Ollama.** Waves declare it (`documentation-init` is
  meant to be confined to `.ai/**`), and the Ollama tool loop honours it — but hosted CLI
  providers still get full write access whenever `allow_edits` is true.
- **Workflow files are not injected** into prompts yet, only references and rules.
- **Sessions are not resumed** across waves — every wave is a fresh invocation, and the
  handoff happens through files.
- **Profile detection for validation still uses the session's active profiles** when the
  runner does not have a precise touched-path list; scoped **test** commands use git diff
  against the open cycle's base branch instead.

---

## Status

**Implemented and usable**

| Area | Commands / features |
|---|---|
| Project setup | `agent_builder init` — detection, manifest, bundles, adapters, gitignore |
| Profiles | `profile list/show/detect/validate/scaffold`, inheritance, packs, resolution |
| Agents | `agent set/show/swap` — Claude, Cursor, and Ollama adapters |
| Tasks | `task init/show/fetch/answer/abort` — `--scope` for path-limited profiles, Jira issues fetched into context |
| Waves | `wave list/run/approve/plan/retry/skip/logs` — session, lock, prompt composition, validation |
| Diagnostics | `doctor` — toolchain, provider install and auth, agent and repo readiness |
| MCP | `mcp catalog/add/remove/list` — per-repo servers with per-role gating |
| Git | `branch start/base`, `done` — git-flow branching and the confirmed commits that close a task |

**Not yet implemented** — these commands exit 1: `agent_builder sync`, `agent_builder auth`.

### Jira subtask work cycles

With Atlassian enabled, `agent_builder work PROJ-123` reads the issue and every direct
subtask. Pending subtasks are ordered by Jira priority, with the issue key as a
stable tie-breaker. An interactive selector defaults to the first pending item;
enter `0` to pause. Without a terminal, use `agent_builder work --subtask PROJ-124` to
select explicitly. `--yes` does not choose a subtask for you.

The selected subtask is the implementation scope. The parent and sibling
subtasks provide context. Every selection starts a fresh wave session and clears
previous task context. Issues without subtasks start the existing workflow
directly. `agent_builder work fetch` refreshes the whole context.

Starting work moves the issue (and parent) to an available in-progress state.
After the workflow, `agent_builder done` commits and performs the configured Git workflow,
then updates Jira and returns to the selector. With PR-based Git flow the default
finish status is `In Review`; otherwise it is a state in Jira's done category.
Configure exact status names for your project when these defaults do not fit:

```yaml
integrations:
  jira:
    enabled: true
    sync_status: true
    states:
      start: In Progress
      finish: In Review
      parent_finish: Done
```

agent_builder only uses available direct transitions and verifies the resulting state.
Ambiguous transitions or required fields stop synchronization with an error.
The parent closes only when a fresh Jira read shows all subtasks in the done
category. Delivered subtasks awaiting review are excluded from the next selector;
run `agent_builder work` after review to refresh and close the parent. Set
`sync_status: false` for a read-only cycle. `--no-fetch` retains the manual ticket
context workflow without Jira orchestration.

Progress lives in `.ai/local/jira-cycle.json`, independently of individual work
sessions. If remote closure fails, retry `agent_builder done`: saved commits are not
created again, and successful Git completion is not repeated after a Jira failure.
`agent_builder done --dry-run` never changes Jira. `agent_builder work abort` discards a cycle without
reverting Jira states. A pending closure must finish before aborting.

Jira transition access is granted only to the dedicated synchronization call;
the planner's normal MCP allowlist remains read-only. Claude enforces the per-call
allowlist; Cursor and OpenCode rely on provider/account permissions. agent_builder still
uses the provider's login and does not store Atlassian credentials.


### Autonomous Jira cycle

Follow the [complete example](#complete-example-project-setup-fallbacks-atlassian-and-cycle-mode)
for setup, agent backups, OAuth, states and daily operation. The core commands are:

```bash
agent_builder cycle jira --base develop --loop
agent_builder cycle jira --status
```

Only items individually labelled `agent_builder` are eligible. One PR stays open per item until
its approved changes merge; then Jira moves to done and the cycle advances. Pause with
Ctrl-C and resume with `agent_builder cycle jira --loop`.
