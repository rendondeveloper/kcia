"""Validate the `e2e` section of plan metadata for Maestro-enabled profiles."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
import yaml

from agent_builder.profiles.inheritance import resolve_inheritance
from agent_builder.profiles.loader import load_registry
from agent_builder.waves.session import load_manifest
from agent_builder.waves.plan_metadata import _first_metadata_block

class PlanE2eError(ValueError):
    """plan.md does not satisfy the Maestro plan contract."""


@dataclass(frozen=True)
class E2eCase:
    id: str
    flow: str
    initial_state: str
    test_data: str
    expected_result: str


@dataclass(frozen=True)
class PlanE2e:
    cases: tuple[E2eCase, ...] = ()
    none_reason: str | None = None


def _parse_e2e_block(raw: object) -> PlanE2e | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise PlanE2eError("e2e must be a mapping with `cases` or `none`")
    if "none" in raw:
        none = raw["none"]
        if not isinstance(none, dict):
            raise PlanE2eError("e2e.none must be a mapping with `reason`")
        reason = str(none.get("reason", "")).strip()
        if not reason:
            raise PlanE2eError("e2e.none.reason is required when Maestro is not used")
        if raw.get("cases"):
            raise PlanE2eError("e2e cannot declare both `cases` and `none`")
        return PlanE2e(none_reason=reason)
    cases_raw = raw.get("cases")
    if cases_raw is None:
        raise PlanE2eError("e2e must declare `cases` or `none`")
    if not isinstance(cases_raw, list) or not cases_raw:
        raise PlanE2eError("e2e.cases must be a non-empty list")
    cases: list[E2eCase] = []
    for index, item in enumerate(cases_raw):
        if not isinstance(item, dict):
            raise PlanE2eError(f"e2e.cases[{index}] must be a mapping")
        for key in ("id", "flow", "initial_state", "test_data", "expected_result"):
            value = str(item.get(key, "")).strip()
            if not value:
                raise PlanE2eError(f"e2e.cases[{index}].{key} is required")
        cases.append(
            E2eCase(
                id=str(item["id"]).strip(),
                flow=str(item["flow"]).strip(),
                initial_state=str(item["initial_state"]).strip(),
                test_data=str(item["test_data"]).strip(),
                expected_result=str(item["expected_result"]).strip(),
            )
        )
    return PlanE2e(cases=tuple(cases))


def parse_plan_e2e(plan_text: str) -> PlanE2e | None:
    """Return parsed plan e2e metadata, or None when the block omits `e2e`."""
    data = _first_metadata_block(plan_text)
    if data is None or "e2e" not in data:
        return None
    return _parse_e2e_block(data.get("e2e"))


def profiles_requiring_e2e_plan(repo_root: Path, profile_ids: list[str]) -> list[str]:
    """Profile ids that declare `e2e.enabled` and need plan metadata."""
    registry = load_registry(repo_root)
    required: list[str] = []
    for profile_id in profile_ids:
        if profile_id not in registry.profiles:
            continue
        resolved = resolve_inheritance(profile_id, registry)
        if resolved.e2e.get("enabled"):
            required.append(profile_id)
    return required


def validate_plan_e2e_for_profiles(
    plan_text: str,
    repo_root: Path,
    profile_ids: list[str],
) -> None:
    """Raise PlanE2eError when Maestro-enabled profiles lack a valid e2e block."""
    required = profiles_requiring_e2e_plan(repo_root, profile_ids)
    if not required:
        return
    parsed = parse_plan_e2e(plan_text)
    if parsed is None:
        ids = ", ".join(sorted(required))
        raise PlanE2eError(
            f"plan metadata must include `e2e` (cases or none with reason) for: {ids}"
        )


def e2e_config_missing_error(repo_root: Path, profile_ids: list[str]) -> str | None:
    """Message when `.ai/e2e.yaml` is required but absent or disabled."""
    required = profiles_requiring_e2e_plan(repo_root, profile_ids)
    if not required:
        return None
    path = repo_root / ".ai" / "e2e.yaml"
    if not path.is_file():
        return (
            "Maestro E2E is enabled for this task but `.ai/e2e.yaml` is missing. "
            "Run `agent_builder e2e init` (or set `enabled: false` to opt out)."
        )
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError:
        return "`.ai/e2e.yaml` is not valid YAML."
    if not isinstance(data, dict):
        return "`.ai/e2e.yaml` must be a mapping."
    if data.get("enabled") is False:
        return None
    plan_text = (repo_root / ".ai" / "context" / "plan.md").read_text(encoding="utf-8")
    parsed = parse_plan_e2e(plan_text)
    if parsed is None or parsed.none_reason:
        return None
    if not data.get("apps"):
        return "`.ai/e2e.yaml` has no `apps` configured. Run `agent_builder e2e init`."
    return None


def active_profile_ids_for_plan(repo_root: Path, plan_text: str) -> list[str]:
    """Profile ids from the execution block, or manifest defaults."""
    from agent_builder.waves.plan_execution import parse_execution_block

    executions = parse_execution_block(plan_text)
    if executions:
        return [e.profile_id for e in executions]
    manifest = load_manifest(repo_root)
    if manifest is None:
        return []
    return [entry.id for entry in manifest.profiles]