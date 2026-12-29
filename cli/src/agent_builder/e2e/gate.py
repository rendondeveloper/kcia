"""E2E gate for the implementation wave (after lint/tests)."""

from __future__ import annotations

from pathlib import Path

from agent_builder.e2e.devices import E2eEnvironmentError
from agent_builder.e2e.evidence import evidence_is_current
from agent_builder.e2e.plan import parse_plan_e2e
from agent_builder.e2e.runner import run_e2e_flows
from agent_builder.e2e.selection import task_flow_selection
from agent_builder.profiles.inheritance import resolve_inheritance
from agent_builder.profiles.loader import load_registry
from agent_builder.waves.session import Session

MAX_E2E_REPAIR_ROUNDS = 3


def profiles_needing_e2e_gate(repo_root: Path, profile_ids: list[str]) -> list[str]:
    registry = load_registry(repo_root)
    out: list[str] = []
    plan_path = repo_root / ".ai" / "context" / "plan.md"
    plan_text = plan_path.read_text(encoding="utf-8") if plan_path.is_file() else ""
    plan_e2e = parse_plan_e2e(plan_text)
    if plan_e2e is None or plan_e2e.none_reason:
        return []

    for profile_id in profile_ids:
        if profile_id not in registry.profiles:
            continue
        resolved = resolve_inheritance(profile_id, registry)
        if resolved.e2e.get("enabled"):
            out.append(profile_id)
    return out


def run_task_e2e_gate(repo_root: Path, profile_id: str) -> None:
    """Run Maestro for one profile or raise with repairable / environment errors."""
    flows, skipped = task_flow_selection(repo_root, profile_id)
    if not flows:
        return
    outcome = run_e2e_flows(repo_root, platforms=None, flows=flows)
    if outcome.message and "environment" in outcome.message.lower():
        raise E2eEnvironmentError(outcome.message)
    if not outcome.success:
        detail = outcome.message or "Maestro E2E failed"
        if skipped:
            detail += f"; skipped dependent flows: {', '.join(p.name for p in skipped)}"
        raise RuntimeError(detail)


def assert_done_e2e_evidence(repo_root: Path, session: Session) -> str | None:
    profile_ids = session.data.get("active_profiles") or []
    if not profiles_needing_e2e_gate(repo_root, profile_ids):
        return None
    ok, reason = evidence_is_current(repo_root)
    if not ok:
        return reason
    return None