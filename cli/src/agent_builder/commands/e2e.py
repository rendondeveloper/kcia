"""Maestro E2E commands: init, run, regression."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer

from agent_builder.e2e.config import write_e2e_init
from agent_builder.e2e.regression import run_regression
from agent_builder.e2e.runner import run_e2e_flows
from agent_builder.paths import find_repo_root

app = typer.Typer(help="Maestro end-to-end tests for Flutter mobile projects.", no_args_is_help=True)


def _repo() -> Path:
    repo = find_repo_root()
    if repo is None:
        typer.echo("No git repository found.")
        raise typer.Exit(code=1)
    return repo


@app.command("init")
def e2e_init(
    app_cwd: str = typer.Option(".", "--app-cwd", help="Flutter app directory relative to repo root."),
) -> None:
    """Draft `.ai/e2e.yaml` when missing."""
    repo = _repo()
    path = write_e2e_init(repo, app_cwd=app_cwd)
    if path.exists():
        typer.echo(f"E2E config: {path}")
        if path.read_text(encoding="utf-8").count("com.example.app"):
            typer.echo("Edit app ids, build commands, and devices before running flows.")


@app.command("run")
def e2e_run(
    platform: Optional[str] = typer.Option(None, "--platform", help="android or ios"),
    flow: list[str] = typer.Option([], "--flow", help="Flow path relative to maestro dir (repeatable)."),
    app: Optional[str] = typer.Option(None, "--app", help="App id from `.ai/e2e.yaml`."),
) -> None:
    """Build, install, and run one or more Maestro flows."""
    repo = _repo()
    from agent_builder.e2e.config import load_e2e_config
    from agent_builder.e2e.runner import _app_cwd, _resolve_app

    config = load_e2e_config(repo)
    if config is None:
        typer.echo("E2E disabled or `.ai/e2e.yaml` missing. Run `agent_builder e2e init`.")
        raise typer.Exit(code=1)
    app_cfg = _resolve_app(config, app)
    maestro_dir = _app_cwd(repo, app_cfg) / app_cfg.maestro_dir
    if not flow:
        typer.echo("Pass at least one --flow.")
        raise typer.Exit(code=1)
    flows = [maestro_dir / item for item in flow]
    platforms = [platform] if platform else None
    outcome = run_e2e_flows(repo, platforms=platforms, flows=flows, app_id=app)
    if outcome.message:
        typer.echo(outcome.message)
    if not outcome.success:
        raise typer.Exit(code=1)
    typer.echo(f"Evidence: {outcome.evidence_path}")


@app.command("regression")
def e2e_regression(
    platform: Optional[str] = typer.Option(None, "--platform", help="android or ios"),
    rerun_failed: bool = typer.Option(False, "--rerun-failed", help="Repeat only last failures."),
) -> None:
    """Run the full Maestro suite (manual; not part of `work`)."""
    repo = _repo()
    platforms = [platform] if platform else None

    def progress(done: int, total: int, name: str, plat: str) -> None:
        typer.echo(f"{done}/{total} {plat} {name}")

    result = run_regression(
        repo,
        platforms=platforms,
        rerun_failed=rerun_failed,
        on_progress=progress,
    )
    typer.echo(f"passed: {len(result.passed)}, failed: {len(result.failed)}, flaky: {len(result.flaky)}")
    if result.flaky:
        typer.echo("warning: flaky flows passed on retry")
    raise typer.Exit(code=result.exit_code)