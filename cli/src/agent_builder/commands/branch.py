"""Git-flow branching for the active task."""

from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path
from typing import Optional

import typer

from agent_builder.git.commit import COMMIT_TYPES, infer_commit_type
from agent_builder.git.cycle import is_cycle_open, open_cycle
from agent_builder.git.flow import (
    BaseBranch,
    ON_DONE_PR,
    branch_name,
    detect_base_branch,
    git_config_path,
    GitFlowConfigError,
    load_flow,
    normalize_reviewer_identifier,
    save_base_branch,
    save_flow,
)
from agent_builder.git.repo import (
    GitError,
    branch_exists,
    create_branch,
    current_branch,
    is_dirty,
    is_git_repo,
)
from agent_builder.paths import find_repo_root
from agent_builder.waves import plan_metadata
from agent_builder.waves.session import Session

app = typer.Typer(help="Git-flow branch helpers.", no_args_is_help=True)


def load_repo() -> Path:
    repo = find_repo_root()
    if repo is None or not is_git_repo(repo):
        typer.echo("No git repository found. Run `git init` or work from a repo root.")
        raise typer.Exit(code=1)
    return repo


def task_context(repo: Path) -> tuple[str | None, str | None]:
    """(ticket key, title) of the active task, if there is one."""
    try:
        session = Session.load(repo)
    except (FileNotFoundError, ValueError):
        return None, None
    task = session.data.get("task")
    if not isinstance(task, dict):
        return None, None
    return task.get("ticket_key"), task.get("title")


def interactive() -> bool:
    """Whether there is a human to answer a question."""
    return sys.stdin.isatty()


def resolve_base(repo: Path, explicit: str | None, *, assume_yes: bool) -> str:
    """Settle on a base branch, asking when the repository does not make it obvious."""
    if explicit:
        if not branch_exists(repo, explicit):
            typer.echo(f"Branch `{explicit}` does not exist in this repository.")
            raise typer.Exit(code=1)
        save_base_branch(repo, explicit)
        return explicit

    detected: BaseBranch = detect_base_branch(repo)
    if detected.certain:
        typer.echo(f"Base branch: {detected.name} ({detected.reason}).")
        return detected.name

    if assume_yes or not interactive():
        typer.echo(
            f"Cannot tell which branch to start from — {detected.reason}. "
            "Pass `agent_builder branch start --base <branch>`."
        )
        raise typer.Exit(code=1)

    typer.echo(f"Cannot tell which branch to start from — {detected.reason}.")
    typer.echo("")
    candidates = list(detected.candidates) or [current_branch(repo)]
    for index, name in enumerate(candidates, start=1):
        marker = "  (current)" if name == current_branch(repo) else ""
        typer.echo(f"  {index}. {name}{marker}")
    typer.echo("")
    choice = typer.prompt(
        "Start from which branch? (number, or type a branch name)",
        default="1",
    ).strip()
    if choice.isdigit() and 1 <= int(choice) <= len(candidates):
        chosen = candidates[int(choice) - 1]
    else:
        chosen = choice
    if not branch_exists(repo, chosen):
        typer.echo(f"Branch `{chosen}` does not exist in this repository.")
        raise typer.Exit(code=1)
    save_base_branch(repo, chosen)
    typer.echo(f"Remembered `{chosen}` as this repository's base branch.")
    return chosen


@app.command("config")
def branch_config() -> None:
    """Show the branching model `agent_builder init` recorded, and where to change it."""
    repo = load_repo()
    flow = load_flow(repo)
    if not flow.configured:
        typer.echo("Not configured yet — run `agent_builder init` to decide the branching model.")
        typer.echo("Until then `agent_builder work` leaves you on the current branch.")
        return
    typer.echo(flow.describe() + ".")
    if flow.main_branch:
        typer.echo(f"  main:    {flow.main_branch}")
    if flow.develop_branch:
        typer.echo(f"  develop: {flow.develop_branch}")
    if flow.base_branch:
        typer.echo(f"  base:    {flow.base_branch}")
    if flow.uses_gitflow:
        typer.echo(f"  on done: {flow.on_done}")
        if flow.on_done == ON_DONE_PR:
            if flow.reviewers:
                typer.echo(f"  reviewers: {', '.join(flow.reviewers)}")
            else:
                typer.echo("  reviewers: none")
    typer.echo("")
    typer.echo(f"Edit {git_config_path(repo)} to change it.")


def _require_initialized_flow(repo: Path):
    try:
        flow = load_flow(repo)
    except GitFlowConfigError as exc:
        typer.echo(str(exc))
        raise typer.Exit(code=1) from exc
    if not flow.configured:
        typer.echo("Git flow is not configured yet. Run `agent_builder init` first.")
        raise typer.Exit(code=1)
    return flow


def _pr_reviewer_inactive_hint(flow) -> None:
    if flow.uses_gitflow and flow.on_done == ON_DONE_PR:
        return
    typer.echo(
        "Note: reviewers apply only when git flow closes tasks with `on_done: pr`."
    )


reviewer_app = typer.Typer(help="Configure GitHub PR reviewers for agent_builder-opened pull requests.")
app.add_typer(reviewer_app, name="reviewer")


@reviewer_app.command("add")
def reviewer_add(
    handles: list[str] = typer.Argument(..., help="GitHub user or organization/team slug."),
) -> None:
    """Add one or more PR reviewers stored in `.ai/local/git.yaml`."""
    repo = load_repo()
    flow = _require_initialized_flow(repo)
    normalized: list[str] = []
    for handle in handles:
        try:
            normalized.append(normalize_reviewer_identifier(handle))
        except ValueError as exc:
            typer.echo(str(exc))
            raise typer.Exit(code=1) from exc
    by_key = {item.casefold(): item for item in flow.reviewers}
    added: list[str] = []
    already: list[str] = []
    for handle in normalized:
        key = handle.casefold()
        if key in by_key:
            already.append(by_key[key])
            continue
        by_key[key] = handle
        added.append(handle)
    if added:
        order_keys = [item.casefold() for item in flow.reviewers]
        order_keys.extend(item.casefold() for item in added)
        seen: set[str] = set()
        merged_list: list[str] = []
        for key in order_keys:
            if key in seen:
                continue
            seen.add(key)
            merged_list.append(by_key[key])
        save_flow(repo, replace(flow, reviewers=tuple(merged_list)))
    if added:
        typer.echo("Added PR reviewers:")
        for name in added:
            typer.echo(f"  {name}")
    if already:
        typer.echo("Already configured:")
        for name in already:
            typer.echo(f"  {name}")
    if added or already:
        typer.echo("GitHub will request these reviewers when agent_builder opens or resumes a PR.")
    _pr_reviewer_inactive_hint(flow)


@reviewer_app.command("remove")
def reviewer_remove(
    handles: list[str] = typer.Argument(..., help="GitHub user or organization/team slug."),
) -> None:
    """Remove one or more configured PR reviewers."""
    repo = load_repo()
    flow = _require_initialized_flow(repo)
    normalized: list[str] = []
    for handle in handles:
        try:
            normalized.append(normalize_reviewer_identifier(handle))
        except ValueError as exc:
            typer.echo(str(exc))
            raise typer.Exit(code=1) from exc
    remove_keys = {handle.casefold() for handle in normalized}
    remaining = [item for item in flow.reviewers if item.casefold() not in remove_keys]
    found_keys = {item.casefold() for item in flow.reviewers} & remove_keys
    missing = [handle for handle in normalized if handle.casefold() not in found_keys]
    if missing:
        typer.echo(f"Reviewer not configured: {', '.join(missing)}")
        raise typer.Exit(code=1)
    removed = [item for item in flow.reviewers if item.casefold() in remove_keys]
    save_flow(repo, replace(flow, reviewers=tuple(remaining)))
    typer.echo("Removed PR reviewers:")
    for name in removed:
        typer.echo(f"  {name}")
    if remaining:
        typer.echo("Configured PR reviewers:")
        for name in remaining:
            typer.echo(f"  {name}")
    else:
        typer.echo("No PR reviewers configured.")


@reviewer_app.command("list")
def reviewer_list() -> None:
    """List configured PR reviewers."""
    repo = load_repo()
    flow = _require_initialized_flow(repo)
    if not flow.reviewers:
        typer.echo("No PR reviewers configured.")
        typer.echo("Add one with `agent_builder branch reviewer add <github-handle>`.")
        return
    typer.echo("Configured PR reviewers:")
    for name in flow.reviewers:
        typer.echo(f"  {name}")
    typer.echo("Used by normal and Jira-cycle PR flows.")


@app.command("base")
def branch_base() -> None:
    """Show the branch a new task would start from."""
    repo = load_repo()
    try:
        detected = detect_base_branch(repo)
    except GitError as exc:
        typer.echo(str(exc))
        raise typer.Exit(code=1) from exc
    typer.echo(f"current: {current_branch(repo)}")
    typer.echo(f"base:    {detected.name}")
    typer.echo(f"reason:  {detected.reason}")
    if not detected.certain:
        typer.echo("")
        typer.echo("Not certain — `agent_builder branch start` will ask, or pass `--base <branch>`.")


@app.command("start")
def branch_start(
    subject: Optional[str] = typer.Argument(
        None, help="What the branch is for; defaults to the active task's title."
    ),
    commit_type: Optional[str] = typer.Option(
        None, "--type", "-t", help=f"One of: {', '.join(COMMIT_TYPES)}."
    ),
    base: Optional[str] = typer.Option(None, "--base", "-b", help="Branch to start from."),
    name: Optional[str] = typer.Option(None, "--name", help="Use this branch name verbatim."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Do not ask for confirmation."),
) -> None:
    """Create the git-flow branch for the active task."""
    repo = load_repo()
    if is_cycle_open(repo):
        from agent_builder.git.cycle import load_cycle

        open_branch = load_cycle(repo)
        if open_branch is not None:
            typer.echo(
                f"Work cycle already open on `{open_branch.branch}`. "
                "Run `agent_builder done` to close it before starting another branch."
            )
            raise typer.Exit(code=1)

    ticket, title = task_context(repo)
    plan = plan_metadata.load(repo)

    text = subject or (plan.title if plan else None) or title
    if not text:
        typer.echo("No active task. Pass a subject: `agent_builder branch start \"add the loader\"`.")
        raise typer.Exit(code=1)
    ticket = (plan.ticket if plan else None) or ticket

    resolved_type = commit_type or (plan.type if plan else None) or infer_commit_type(text, ["src"])
    if resolved_type not in COMMIT_TYPES:
        typer.echo(f"Unknown type '{resolved_type}'; use one of {', '.join(COMMIT_TYPES)}.")
        raise typer.Exit(code=1)

    try:
        base_branch = resolve_base(repo, base, assume_yes=yes)
        target = name or branch_name(resolved_type, ticket=ticket, subject=text)

        if branch_exists(repo, target):
            typer.echo(f"Branch `{target}` already exists. Check it out, or pass `--name`.")
            raise typer.Exit(code=1)

        typer.echo("")
        typer.echo(f"  {base_branch}  ->  {target}")
        if is_dirty(repo):
            typer.echo("")
            typer.echo("  note: uncommitted changes travel with you onto the new branch.")
        typer.echo("")
        if not yes and not typer.confirm("Create it?", default=True):
            typer.echo("Nothing done.")
            raise typer.Exit(code=1)

        create_branch(repo, target, base=base_branch)
    except GitError as exc:
        typer.echo(str(exc))
        raise typer.Exit(code=1) from exc

    typer.echo(f"On branch {target}.")

    try:
        session = Session.load(repo)
    except (FileNotFoundError, ValueError):
        return
    task = session.data.get("task")
    if not isinstance(task, dict):
        return
    task["branch"] = target
    task["base_branch"] = base_branch
    session.save()
    open_cycle(repo, target, base_branch, task_id=task.get("id"))
