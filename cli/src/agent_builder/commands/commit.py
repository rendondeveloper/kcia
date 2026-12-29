"""Close a task: review the commits, confirm, and write them."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Optional

import typer

from agent_builder.commands.branch import load_repo
from agent_builder.git.commit import (
    COMMIT_TYPES,
    NothingToCommit,
    PlannedCommit,
    plan_commits,
)
from agent_builder.git.cycle import close_cycle
from agent_builder.git.flow import ON_DONE_MERGE, ON_DONE_PR, load_flow
from agent_builder.integrations import github_reviews
from agent_builder.git.repo import (
    GH_BIN,
    GitError,
    checkout,
    commit as git_commit,
    current_branch,
    branch_exists,
    delete_local_branch,
    delete_remote_branch,
    fetch,
    gh_available,
    merge_no_ff,
    pull,
    push as git_push,
    remote_branch_exists,
    remotes,
    stage,
    unstage_all,
)
from agent_builder.waves.progress import StepProgress
from agent_builder.history import index, log
from agent_builder.waves.definitions import load_waves
from agent_builder.waves import plan_metadata
from agent_builder.waves.session import Session, session_path

MAX_LISTED_PATHS = 12
_NON_ENGLISH_CHARS = frozenset("ñÑ¿¡")


def _session(repo: Path) -> Session | None:
    """The active task, or None. A committing user is never blocked by a bad session file."""
    try:
        session = Session.load(repo)
    except (FileNotFoundError, ValueError):
        return None
    return session if isinstance(session.data.get("task"), dict) else None


def _unfinished_waves(session: Session) -> list[str]:
    return [
        wave.id
        for wave in load_waves()
        if session.wave_status(wave.id) not in ("completed", "skipped")
    ]


def _render(commits: list[PlannedCommit], branch: str) -> None:
    typer.echo("")
    typer.echo(f"On branch {branch}:")
    for index, planned in enumerate(commits, start=1):
        typer.echo("")
        typer.echo(f"  Commit {index} ({planned.kind})")
        typer.echo(f"    {planned.message}")
        for path in planned.paths[:MAX_LISTED_PATHS]:
            typer.echo(f"      {path}")
        extra = len(planned.paths) - MAX_LISTED_PATHS
        if extra > 0:
            typer.echo(f"      … and {extra} more file(s)")
    typer.echo("")


def _files_from_planned(commits: list[PlannedCommit]) -> list[dict[str, str]]:
    seen: set[str] = set()
    files: list[dict[str, str]] = []
    for planned in commits:
        for path in planned.paths:
            if path not in seen:
                seen.add(path)
                files.append({"path": path, "change": "modified"})
    return files


def _auto_log_session(
    repo: Path,
    *,
    title: str,
    summary: str,
    decisions: list[str],
    commits: list[PlannedCommit],
    commit_sha: str,
    task_id: str | None,
) -> None:
    checked = [title, summary, *decisions]
    offending = next(
        (text for text in checked if any(char in _NON_ENGLISH_CHARS for char in text)),
        None,
    )
    if offending is not None:
        typer.echo(
            "Session was not saved: session history must be written in English "
            f"(found non-English characters in: {offending!r})."
        )
        return
    try:
        entry = log.entry_from_git(
            repo,
            title=title,
            summary=summary,
            decisions=decisions,
            files=_files_from_planned(commits),
            commit_sha=commit_sha,
            task_id=task_id,
        )
        log.append_entry(repo, entry)
        index.sync(repo, entry)
    except OSError as exc:
        typer.echo(f"Session was not saved: {exc}")
        return
    except Exception as exc:  # noqa: BLE001 - index failure must not undo a successful done
        typer.echo(f"Session was not saved: {exc}")
        return
    typer.echo(f"Session {entry.id} saved.")


def _open_pr(repo: Path, branch: str, title: str, base: str | None) -> str:
    if not gh_available():
        typer.echo(
            "`gh` is not installed, so no pull request was opened. "
            "Install it (https://cli.github.com) and re-run, or open the PR yourself."
        )
        raise typer.Exit(code=1)
    existing = subprocess.run(
        [GH_BIN, "pr", "list", "--head", branch, "--state", "open", "--json", "url,baseRefName"],
        cwd=repo, capture_output=True, text=True,
    )
    if existing.returncode == 0:
        import json
        try:
            matches = json.loads(existing.stdout)
        except ValueError:
            matches = []
        for match in matches if isinstance(matches, list) else []:
            if not base or match.get("baseRefName") == base:
                typer.echo(match["url"])
                return str(match["url"])
    args = [GH_BIN, "pr", "create", "--title", title, "--body", "", "--head", branch]
    if base:
        args += ["--base", base]
    result = subprocess.run(args, cwd=repo, capture_output=True, text=True)
    if result.returncode != 0:
        typer.echo(f"gh pr create failed: {(result.stderr or result.stdout).strip()}")
        raise typer.Exit(code=1)
    url = result.stdout.strip()
    if url:
        typer.echo(url)
        return url
    return ""


def _run_step(label: str, action, *, repo: Path | None = None) -> None:
    session = _session(repo) if repo else None
    checkpoint = session.data.get("done_checkpoint") if session else None
    if checkpoint and label in checkpoint.get("git_steps", []):
        return
    typer.echo(label)
    with StepProgress(label):
        action()
    if checkpoint is not None:
        checkpoint.setdefault("git_steps", []).append(label)
        session.save()


def _remote_name(repo: Path) -> str:
    names = remotes(repo)
    if not names:
        typer.echo(
            "No git remote configured. Add one with `git remote add origin <url>`."
        )
        raise typer.Exit(code=1)
    return "origin" if "origin" in names else names[0]


def _push_branch(repo: Path, branch: str, *, remote: str) -> None:
    _run_step(
        f"Pushing `{branch}`",
        lambda: git_push(repo, branch, remote=remote), repo=repo,
    )
    typer.echo(f"Pushed `{branch}`.")


def _finish_current_branch(repo: Path, branch: str) -> str | None:
    remote = _remote_name(repo)
    _push_branch(repo, branch, remote=remote)
    return None


def _finish_gitflow_pr(repo: Path, branch: str, title: str, base: str) -> str:
    if not gh_available():
        typer.echo(
            "`gh` is not installed, so the pull request could not be opened. "
            "Install it (https://cli.github.com) and re-run."
        )
        raise typer.Exit(code=1)
    remote = _remote_name(repo)
    _push_branch(repo, branch, remote=remote)
    typer.echo(f"Opening PR to `{base}`")
    with StepProgress(f"Opening PR to `{base}`"):
        url = _open_pr(repo, branch, title, base)
    typer.echo(f"Opened PR to `{base}`.")
    return url


def _finish_gitflow_merge(repo: Path, branch: str, base: str) -> str | None:
    if branch == base:
        typer.echo(
            f"Already on `{base}`; nothing to merge. Push this branch or switch "
            "to the task branch first."
        )
        raise typer.Exit(code=1)
    remote = _remote_name(repo)
    _run_step(f"Fetching `{remote}`", lambda: fetch(repo, remote), repo=repo)
    _run_step(f"Checking out `{base}`", lambda: checkout(repo, base))
    _run_step(f"Pulling `{remote}/{base}`", lambda: pull(repo, base, remote=remote), repo=repo)
    _run_step(
        f"Merging `{branch}` into `{base}`",
        lambda: merge_no_ff(repo, branch), repo=repo,
    )
    _run_step(
        f"Pushing `{base}`",
        lambda: git_push(repo, base, remote=remote), repo=repo,
    )
    _run_step(
        f"Deleting `{branch}` locally",
        lambda: delete_local_branch(repo, branch) if branch_exists(repo, branch) else None, repo=repo,
    )
    if remote_branch_exists(repo, branch, remote=remote):
        _run_step(
            f"Deleting `{branch}` on `{remote}`",
            lambda: delete_remote_branch(repo, branch, remote=remote), repo=repo,
        )
    typer.echo(f"Merged `{branch}` into `{base}`.")
    return None


def _request_configured_reviewers(repo: Path, pr_url: str) -> None:
    flow = load_flow(repo)
    if flow.uses_gitflow and flow.on_done == ON_DONE_PR and flow.reviewers:
        github_reviews.request_reviewers(repo, pr_url, flow.reviewers)
        names = ", ".join(flow.reviewers)
        typer.echo(f"Requested PR review from: {names}")


def _after_commit(
    repo: Path,
    *,
    branch: str,
    title: str,
    session_base: str | None,
) -> str | None:
    flow = load_flow(repo)
    if flow.uses_gitflow:
        base = session_base or flow.base_branch
        if not base:
            typer.echo("Git flow is on, but no base branch is configured.")
            raise typer.Exit(code=1)
        if flow.on_done == ON_DONE_MERGE:
            return _finish_gitflow_merge(repo, branch, base)
        return _finish_gitflow_pr(repo, branch, title, base)
    return _finish_current_branch(repo, branch)


def _complete_saved_done(repo: Path, session: Session) -> None:
    """Retry remote completion without creating the commits again."""
    from agent_builder.commands import jira as jira_commands
    from agent_builder.integrations.jira_cycle import JiraError

    checkpoint = session.data["done_checkpoint"]
    flow = load_flow(repo)
    auto_pr_cycle = (
        bool(session.data.get("jira_autocycle"))
        and flow.uses_gitflow
        and flow.on_done != ON_DONE_MERGE
    )
    if auto_pr_cycle and checkpoint.get("awaiting_pr_approval") and not checkpoint.get("merged"):
        url = checkpoint.get("pull_request_url") or "the pull request"
        typer.echo(f"Autocycle is waiting for PR approval: {url}")
        return
    try:
        if not checkpoint.get("git_finished"):
            pr_url = _after_commit(repo, branch=checkpoint["branch"], title=checkpoint["title"],
                                   session_base=checkpoint.get("base"))
            refreshed = Session.load(repo)
            checkpoint.update(refreshed.data.get("done_checkpoint", {}))
            if pr_url:
                checkpoint["pull_request_url"] = pr_url
                session.save()
                _request_configured_reviewers(repo, pr_url)
            checkpoint["git_finished"] = True
            session.save()
        if auto_pr_cycle:
            if not checkpoint.get("pull_request_url"):
                raise GitError("The PR URL could not be verified; Jira remains open.")
            from agent_builder.integrations import jira_cycle

            if not checkpoint.get("approval_transitioned"):
                jira_cycle.transition(repo, session.task["ticket_key"], "approval")
                checkpoint["approval_transitioned"] = True
            checkpoint["awaiting_pr_approval"] = True
            session.save()
            url = checkpoint.get("pull_request_url") or "the pull request"
            typer.echo(f"Autocycle opened the PR and is waiting for approval: {url}")
            return
        if session.data.get("jira_cycle") and not checkpoint.get("jira_finished"):
            jira_commands.finish(repo, session)
            checkpoint["jira_finished"] = True
            session.save()
        close_cycle(repo)
        session_path(repo).unlink(missing_ok=True)
        if session.data.get("jira_cycle"):
            jira_commands.continue_cycle(repo)
    except (GitError, JiraError) as exc:
        typer.echo(f"Closure pending: {exc}. Resume with `agent_builder done` (or `agent_builder work` after closure).")
        raise typer.Exit(code=1) from exc


def commit_command(
    subject: Optional[str] = typer.Argument(
        None, help="Commit subject; defaults to the active task's title."
    ),
    commit_type: Optional[str] = typer.Option(
        None, "--type", "-t", help=f"One of: {', '.join(COMMIT_TYPES)}. Inferred when omitted."
    ),
    ticket: Optional[str] = typer.Option(
        None, "--ticket", help="Issue key to prefix the subject with."
    ),
    no_ticket: bool = typer.Option(
        False, "--no-ticket", help="Commit without an issue key even in ticket mode."
    ),
    single: bool = typer.Option(
        False, "--single", help="One commit for plan and code instead of two."
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the confirmation prompt."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Show the commits and stop."),
) -> None:
    """Review and write the commits that close the task.

    Nothing is written until you confirm: the commits, their messages and the
    exact files in each are printed first. On success, the work is also appended
    to `.ai/history/sessions.jsonl` automatically.
    """
    repo = load_repo()
    session = _session(repo)
    if session and session.is_locked():
        typer.echo("A workflow is running; wait for it before closing the task.")
        raise typer.Exit(code=1)
    if session and session.data.get("done_checkpoint"):
        if dry_run:
            typer.echo("Dry run — pending closure would be retried; no changes made.")
            return
        _complete_saved_done(repo, session)
        return
    if session and session.data.get("jira_cycle") and _unfinished_waves(session):
        typer.echo("Finish all workflow waves before closing a Jira task.")
        raise typer.Exit(code=1)
    plan = plan_metadata.load(repo)

    resolved_subject = (
        subject
        or (plan.title if plan else None)
        or (session.task.get("title") if session else None)
    )
    if not resolved_subject:
        typer.echo('No active task. Pass a subject: `agent_builder done "add the loader"`.')
        raise typer.Exit(code=1)

    resolved_ticket = None if no_ticket else (
        ticket
        or (plan.ticket if plan else None)
        or (session.task.get("ticket_key") if session else None)
    )

    if session is not None:
        pending = _unfinished_waves(session)
        if pending:
            typer.echo(f"warning: waves not finished yet — {', '.join(pending)}.")
        from agent_builder.e2e.gate import assert_done_e2e_evidence

        e2e_reason = assert_done_e2e_evidence(repo, session)
        if e2e_reason:
            typer.echo(f"Cannot close the task: {e2e_reason}")
            raise typer.Exit(code=1)

    try:
        commits = plan_commits(
            repo,
            subject=resolved_subject,
            ticket=resolved_ticket,
            commit_type=commit_type,
            plan_type=plan.type if plan else None,
            single=single,
        )
    except NothingToCommit as exc:
        typer.echo(str(exc))
        raise typer.Exit(code=1) from exc
    except (ValueError, GitError) as exc:
        typer.echo(str(exc))
        raise typer.Exit(code=1) from exc

    branch = current_branch(repo)
    _render(commits, branch)

    if dry_run:
        typer.echo("Dry run — nothing was committed.")
        return
    if not yes and not typer.confirm("Commit this?", default=False):
        typer.echo("Nothing was committed.")
        raise typer.Exit(code=1)

    written: list[tuple[str, str]] = []
    try:
        for planned in commits:
            unstage_all(repo)
            stage(repo, planned.paths)
            sha = git_commit(repo, planned.message)
            written.append((sha, planned.message))
            typer.echo(f"[{branch} {sha}] {planned.message}")
    except GitError as exc:
        typer.echo(str(exc))
        if written:
            typer.echo(f"{len(written)} commit(s) were already written; the rest were not.")
        raise typer.Exit(code=1) from exc

    if session is not None:
        session.data.setdefault("commits", []).extend(
            {"sha": sha, "message": message, "branch": branch} for sha, message in written
        )
        session.save()

    if written:
        task_id = session.task.get("id") if session is not None else None
        _auto_log_session(
            repo,
            title=(plan.title if plan else None) or resolved_subject,
            summary=(plan.summary if plan else None) or "",
            decisions=list(plan.decisions) if plan else [],
            commits=commits,
            commit_sha=written[-1][0],
            task_id=task_id,
        )
        session_base = session.task.get("base_branch") if session is not None else None
        if session is not None:
            session.data["done_checkpoint"] = {
                "branch": branch, "title": written[-1][1], "base": session_base,
                "git_finished": False, "jira_finished": False,
            }
            session.save()
            _complete_saved_done(repo, session)
        else:
            try:
                pr_url = _after_commit(
                    repo, branch=branch, title=written[-1][1], session_base=session_base
                )
                if pr_url:
                    _request_configured_reviewers(repo, pr_url)
                close_cycle(repo)
            except GitError as exc:
                typer.echo(str(exc))
                raise typer.Exit(code=1) from exc
