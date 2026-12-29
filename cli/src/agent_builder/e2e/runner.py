"""Build, install, and run selected Maestro flows."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from agent_builder.e2e.config import AppConfig, E2eProjectConfig, PlatformConfig, load_e2e_config
from agent_builder.e2e.devices import (
    E2eEnvironmentError,
    DeviceSession,
    ensure_device,
    install_artifact,
    machine_lock,
)
from agent_builder.e2e.evidence import E2eEvidence, FlowRunRecord, new_run_id, save_evidence
from agent_builder.e2e.exec import run_command
from agent_builder.e2e.fingerprint import compute_fingerprint
from agent_builder.e2e.maestro import capture_hierarchy, run_flow

PlatformId = str


@dataclass
class RunOutcome:
    success: bool
    evidence_path: Path | None
    message: str | None = None


def _app_cwd(repo_root: Path, app: AppConfig) -> Path:
    return (repo_root / (app.cwd or ".")).resolve()


def _load_env_file(path: Path | None) -> dict[str, str]:
    if path is None or not path.is_file():
        return {}
    env: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        if key.startswith("MAESTRO_"):
            env[key.strip()] = value.strip().strip('"').strip("'")
    return env


def _build_command(app_root: Path, platform_cfg: PlatformConfig) -> str:
    cmd = platform_cfg.build_command.strip()
    if cmd.startswith("fvm ") or "flutter" not in cmd:
        return cmd
    for marker in (".fvmrc", ".fvm/fvm_config.json"):
        if (app_root / marker).is_file():
            return f"fvm {cmd}"
    return cmd


def _run_build(app_root: Path, platform_cfg: PlatformConfig) -> None:
    command = _build_command(app_root, platform_cfg)
    result = run_command(["/bin/sh", "-c", command], cwd=str(app_root))
    if result.exit_code != 0:
        raise RuntimeError(f"build failed: {result.stderr or result.stdout}")


def _resolve_app(config: E2eProjectConfig, app_id: str | None) -> AppConfig:
    if app_id:
        for app in config.apps:
            if app.id == app_id:
                return app
        raise ValueError(f"unknown app id {app_id!r}")
    return config.apps[0]


def run_e2e_flows(
    repo_root: Path,
    *,
    platforms: list[PlatformId] | None,
    flows: list[Path],
    app_id: str | None = None,
) -> RunOutcome:
    """Run `flows` on each configured platform (Android then iOS by default)."""
    config = load_e2e_config(repo_root)
    if config is None:
        return RunOutcome(False, None, "E2E is disabled or `.ai/e2e.yaml` is missing")

    app = _resolve_app(config, app_id)
    app_root = _app_cwd(repo_root, app)
    maestro_dir = app_root / app.maestro_dir
    run_id = new_run_id()
    out_dir = repo_root / ".ai" / "local" / "e2e" / run_id
    out_dir.mkdir(parents=True, exist_ok=True)

    platform_order: list[PlatformId] = platforms or list(app.platforms.keys())  # type: ignore[arg-type]
    records: list[FlowRunRecord] = []
    failed: list[str] = []
    flaky: list[str] = []
    passed: list[str] = []

    try:
        with machine_lock():
            for platform in platform_order:
                platform_cfg = app.platforms.get(platform)  # type: ignore[arg-type]
                if platform_cfg is None:
                    continue
                session: DeviceSession = ensure_device(platform, platform_cfg.device)  # type: ignore[arg-type]
                _run_build(app_root, platform_cfg)
                artifact = app_root / platform_cfg.artifact_path
                if not artifact.is_file():
                    raise E2eEnvironmentError(f"build artifact not found: {artifact}")
                install_artifact(platform, session.device_id, artifact)  # type: ignore[arg-type]
                env = {**os.environ, **_load_env_file(app_root / platform_cfg.env_file if platform_cfg.env_file else None)}
                env["APP_ID"] = platform_cfg.app_id

                for flow in flows:
                    rel = flow.relative_to(maestro_dir).as_posix() if flow.is_relative_to(maestro_dir) else flow.name
                    junit = out_dir / f"{platform}-{rel.replace('/', '_')}.xml"
                    code, log_text = run_flow(
                        flow,
                        device_id=session.device_id,
                        platform=platform,
                        junit_path=junit,
                        timeout=float(platform_cfg.flow_timeout_seconds),
                        env=env,
                    )
                    log_path = out_dir / f"{platform}-{rel.replace('/', '_')}.log"
                    log_path.write_text(log_text, encoding="utf-8")
                    status = "passed" if code == 0 else "failed"
                    screenshot_path = None
                    hierarchy_path = None
                    if code != 0:
                        hierarchy_path = out_dir / f"{platform}-{rel.replace('/', '_')}.hierarchy.txt"
                        capture_hierarchy(session.device_id, hierarchy_path)
                        failed.append(f"{platform}:{rel}")
                    else:
                        passed.append(f"{platform}:{rel}")
                    records.append(
                        FlowRunRecord(
                            flow=rel,
                            platform=platform,
                            status=status,
                            log_path=str(log_path),
                            screenshot_path=screenshot_path,
                            hierarchy_path=str(hierarchy_path) if hierarchy_path else None,
                            junit_path=str(junit),
                        )
                    )
    except E2eEnvironmentError as exc:
        return RunOutcome(False, None, str(exc))

    evidence = E2eEvidence(
        run_id=run_id,
        fingerprint=compute_fingerprint(repo_root) or "",
        created_at=run_id,
        records=records,
        passed=passed,
        failed=failed,
        flaky=flaky,
    )
    path = save_evidence(repo_root, evidence)
    return RunOutcome(success=not failed, evidence_path=path, message=None if not failed else "E2E failed")