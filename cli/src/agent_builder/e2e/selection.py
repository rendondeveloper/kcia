"""Choose Maestro flows for a task gate run."""

from __future__ import annotations

from pathlib import Path

from agent_builder.e2e.config import load_e2e_config
from agent_builder.e2e.flows import collect_subflow_dependents, is_subflow_path
from agent_builder.e2e.plan import parse_plan_e2e
from agent_builder.e2e.runner import _app_cwd, _resolve_app
from agent_builder.profiles.inheritance import resolve_inheritance
from agent_builder.profiles.loader import load_registry
from agent_builder.waves.changes import changed_files


def task_flow_selection(repo_root: Path, profile_id: str) -> tuple[list[Path], list[Path]]:
    """Return (flows to run, skipped dependents) for the task gate."""
    registry = load_registry(repo_root)
    resolved = resolve_inheritance(profile_id, registry)
    if not resolved.e2e.get("enabled"):
        return [], []

    config = load_e2e_config(repo_root)
    if config is None:
        return [], []

    plan_path = repo_root / ".ai" / "context" / "plan.md"
    plan_e2e = parse_plan_e2e(plan_path.read_text(encoding="utf-8")) if plan_path.is_file() else None
    if plan_e2e is None or plan_e2e.none_reason:
        return [], []

    app = _resolve_app(config, None)
    app_root = _app_cwd(repo_root, app)
    maestro_dir = app_root / app.maestro_dir
    limit = int(config.subflow_dependent_limit or resolved.e2e.get("subflow_dependent_limit", 5))

    plan_flows: list[Path] = []
    for case in plan_e2e.cases:
        candidate = maestro_dir / case.flow
        if candidate.is_file():
            plan_flows.append(candidate)

    changes = changed_files(repo_root)
    changed_flows = []
    for rel in changes:
        path = (repo_root / rel).resolve() if not rel.is_absolute() else rel.resolve()
        if path.suffix in {".yaml", ".yml"} and maestro_dir.resolve() in path.parents:
            changed_flows.append(path)

    selected: list[Path] = list(plan_flows)
    skipped: list[Path] = []

    for path in changed_flows:
        if path in selected:
            continue
        if is_subflow_path(path):
            extras, skip = collect_subflow_dependents(
                maestro_dir, path, limit=limit, prefer=plan_flows
            )
            for flow in extras:
                if flow not in selected and len(selected) < limit + len(plan_flows):
                    selected.append(flow)
            skipped.extend(skip)
        else:
            selected.append(path)

    # Deduplicate while preserving order
    seen: set[Path] = set()
    ordered: list[Path] = []
    for flow in selected:
        key = flow.resolve()
        if key not in seen:
            seen.add(key)
            ordered.append(flow)
    return ordered, skipped