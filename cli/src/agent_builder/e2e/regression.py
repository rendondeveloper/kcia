"""Full-suite Maestro regression (manual, outside `work`)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import typer

from agent_builder.e2e.config import load_e2e_config
from agent_builder.e2e.devices import E2eEnvironmentError, ensure_device, install_artifact, machine_lock
from agent_builder.e2e.evidence import E2eEvidence, FlowRunRecord, new_run_id, save_evidence
from agent_builder.e2e.fingerprint import compute_fingerprint
from agent_builder.e2e.flows import ordered_flows
from agent_builder.e2e.maestro import capture_hierarchy, run_flow
from agent_builder.e2e.runner import _app_cwd, _load_env_file, _resolve_app, _run_build
import os

PlatformId = str


@dataclass
class RegressionResult:
    exit_code: int
    passed: list[str]
    failed: list[str]
    flaky: list[str]
    not_run: list[str]


def _state_path(repo_root: Path) -> Path:
    return repo_root / ".ai" / "local" / "e2e" / "regression_state.json"


def run_regression(
    repo_root: Path,
    *,
    platforms: list[PlatformId] | None = None,
    rerun_failed: bool = False,
    on_progress: Callable[[int, int, str, str], None] | None = None,
) -> RegressionResult:
    config = load_e2e_config(repo_root)
    if config is None:
        raise typer.Exit(code=1)

    app = _resolve_app(config, None)
    app_root = _app_cwd(repo_root, app)
    maestro_dir = app_root / app.maestro_dir
    order_file = None
    if config.suite_order and config.suite_order.file:
        order_file = app_root / config.suite_order.file
    all_flows = ordered_flows(maestro_dir, order_file)

    if rerun_failed:
        state_path = _state_path(repo_root)
        if not state_path.is_file():
            typer.echo("No previous regression state to rerun.")
            raise typer.Exit(code=1)
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if state.get("fingerprint") != compute_fingerprint(repo_root):
            typer.echo("Code changed since the last regression; full run required.")
            raise typer.Exit(code=1)
        targets = {
            maestro_dir / name if not Path(name).is_absolute() else Path(name)
            for name in state.get("failed", []) + state.get("not_run", [])
        }
        flows = [f for f in all_flows if f in targets or f.name in targets]
    else:
        flows = all_flows

    platform_order = platforms or ["android", "ios"]
    passed: list[str] = []
    failed: list[str] = []
    flaky: list[str] = []
    not_run: list[str] = []
    total = len(flows) * len(platform_order)
    done = 0

    run_id = new_run_id()
    out_dir = repo_root / ".ai" / "local" / "e2e" / f"regression-{run_id}"
    out_dir.mkdir(parents=True, exist_ok=True)
    records: list[FlowRunRecord] = []

    try:
        with machine_lock():
            for platform in platform_order:
                platform_cfg = app.platforms.get(platform)  # type: ignore[arg-type]
                if platform_cfg is None:
                    continue
                session = ensure_device(platform, platform_cfg.device)  # type: ignore[arg-type]
                _run_build(app_root, platform_cfg)
                artifact = app_root / platform_cfg.artifact_path
                if not artifact.is_file():
                    raise E2eEnvironmentError(f"build artifact not found: {artifact}")
                install_artifact(platform, session.device_id, artifact)  # type: ignore[arg-type]
                env = {**os.environ, **_load_env_file(app_root / platform_cfg.env_file if platform_cfg.env_file else None)}
                env["APP_ID"] = platform_cfg.app_id

                for flow in flows:
                    rel = flow.name
                    done += 1
                    if on_progress:
                        on_progress(done, total, rel, platform)

                    def attempt() -> bool:
                        junit = out_dir / f"{platform}-{rel}.xml"
                        code, log_text = run_flow(
                            flow,
                            device_id=session.device_id,
                            platform=platform,
                            junit_path=junit,
                            timeout=float(platform_cfg.flow_timeout_seconds),
                            env=env,
                        )
                        log_path = out_dir / f"{platform}-{rel}.log"
                        log_path.write_text(log_text, encoding="utf-8")
                        key = f"{platform}:{rel}"
                        if code == 0:
                            records.append(
                                FlowRunRecord(flow=rel, platform=platform, status="passed", log_path=str(log_path), junit_path=str(junit))
                            )
                            return True
                        hierarchy_path = out_dir / f"{platform}-{rel}.hierarchy.txt"
                        capture_hierarchy(session.device_id, hierarchy_path)
                        records.append(
                            FlowRunRecord(
                                flow=rel,
                                platform=platform,
                                status="failed",
                                log_path=str(log_path),
                                hierarchy_path=str(hierarchy_path),
                                junit_path=str(junit),
                            )
                        )
                        return False

                    if attempt():
                        passed.append(f"{platform}:{rel}")
                    elif attempt():
                        flaky.append(f"{platform}:{rel}")
                        passed.append(f"{platform}:{rel}")
                    else:
                        failed.append(f"{platform}:{rel}")

    except E2eEnvironmentError as exc:
        typer.echo(str(exc))
        raise typer.Exit(code=1) from exc

    fingerprint = compute_fingerprint(repo_root) or ""
    save_evidence(
        repo_root,
        E2eEvidence(
            run_id=run_id,
            fingerprint=fingerprint,
            created_at=run_id,
            records=records,
            passed=passed,
            failed=failed,
            flaky=flaky,
            not_run=not_run,
        ),
    )
    _state_path(repo_root).write_text(
        json.dumps(
            {"fingerprint": fingerprint, "failed": failed, "not_run": not_run, "flaky": flaky},
            indent=2,
        ),
        encoding="utf-8",
    )
    exit_code = 1 if failed or not_run else 0
    return RegressionResult(exit_code=exit_code, passed=passed, failed=failed, flaky=flaky, not_run=not_run)