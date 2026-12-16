"""Validate → repair loop for waves with `repair_loop` configuration."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from agent_builder.profiles.schema import Manifest
from agent_builder.waves.definitions import RepairLoopConfig, WaveDefinition
from agent_builder.waves.progress import PhaseChange
from agent_builder.waves.session import Session
from agent_builder.waves.validation import (
    ValidationReport,
    format_validation_failures,
    run_validation,
    truncate_for_prompt,
)


@dataclass
class RepairLoopOutcome:
    success: bool
    last_error: str | None = None
    rounds: int = 0


def run_repair_loop(
    *,
    wave: WaveDefinition,
    session: Session,
    manifest: Manifest,
    config: RepairLoopConfig,
    plan_factory: Callable[[set[str] | None], list],
    repair: Callable[[str, int], object],
    on_phase: Callable[[PhaseChange], None] | None,
    should_cancel: Callable[[], bool] | None,
    only_profiles: set[str] | None = None,
    profile_id: str | None = None,
    accumulate_usage: Callable[[object], None] | None = None,
) -> RepairLoopOutcome:
    """Run validation until it passes, optional max_rounds, or cancellation."""
    repo_root = session.repo_root
    log_dir = repo_root / ".ai" / "local" / "validation"
    max_rounds = config.max_rounds
    stall_threshold = config.stall_warning_rounds
    last_signatures: list[str] = []
    round_no = 0
    repair_count = 0
    last_error: str | None = None
    failed_profiles: set[str] | None = None

    while True:
        if should_cancel and should_cancel():
            return RepairLoopOutcome(success=False, last_error="cancelled", rounds=round_no)

        round_no += 1
        _emit_phase(
            on_phase,
            PhaseChange(
                phase="testing",
                round=round_no,
                detail=_testing_detail(plan_factory, failed_profiles),
                profile_id=profile_id,
            ),
        )
        _save_validation_state(
            session,
            wave.id,
            round_no,
            "testing",
            profile_id=profile_id,
        )

        plan = plan_factory(failed_profiles)
        report = run_validation(
            plan,
            retry_limit=1,
            only_profiles=only_profiles,
            should_cancel=should_cancel,
            log_dir=log_dir,
            round_no=round_no,
            wave_id=wave.id,
            on_step_start=lambda step: _step_activity(on_phase, step, round_no, profile_id),
        )

        if should_cancel and should_cancel():
            return RepairLoopOutcome(success=False, last_error="cancelled", rounds=round_no)

        if report.success:
            _emit_phase(
                on_phase,
                PhaseChange(
                    phase="passed",
                    round=round_no,
                    detail=f"all checks passed after {round_no - 1} repair rounds"
                    if round_no > 1
                    else "all checks passed",
                    profile_id=profile_id,
                ),
            )
            _save_validation_state(
                session, wave.id, round_no, "passed", profile_id=profile_id
            )
            session.save()
            return RepairLoopOutcome(success=True, rounds=round_no)

        last_error = format_validation_failures(report)
        sig = _failure_signature(report)
        last_signatures.append(sig)
        if stall_threshold and len(last_signatures) >= stall_threshold:
            recent = last_signatures[-stall_threshold:]
            if len(set(recent)) == 1:
                log_hint = ""
                if report.failures and report.failures[0].log_path:
                    log_hint = f" (log: {report.failures[0].log_path})"
                _emit_phase(
                    on_phase,
                    PhaseChange(
                        phase="stalled",
                        round=round_no,
                        detail=(
                            f"same failure {stall_threshold} rounds in a row — "
                            f"still repairing; Ctrl-C to stop{log_hint}"
                        ),
                        profile_id=profile_id,
                    ),
                )

        failed_profiles = {failure.step.profile_id for failure in report.failures}
        fail_count = len(report.failures)
        _emit_phase(
            on_phase,
            PhaseChange(
                phase="repairing",
                round=round_no,
                detail=f"builder fixing {fail_count} failure(s)",
                profile_id=profile_id,
            ),
        )
        _save_validation_state(
            session,
            wave.id,
            round_no,
            "repairing",
            last_failures=last_error,
            profile_id=profile_id,
        )
        session.save()

        if should_cancel and should_cancel():
            return RepairLoopOutcome(success=False, last_error="cancelled", rounds=round_no)

        if max_rounds is not None and repair_count >= max_rounds:
            return RepairLoopOutcome(
                success=False, last_error=last_error, rounds=round_no
            )

        repair_text = _repair_prompt_text(report, last_error, round_no)
        result = repair(repair_text, round_no)
        repair_count += 1
        if accumulate_usage is not None and result is not None:
            accumulate_usage(result)

        if should_cancel and should_cancel():
            return RepairLoopOutcome(success=False, last_error="cancelled", rounds=round_no)


def effective_repair_config(
    wave: WaveDefinition,
    profile_validation: dict | None,
) -> RepairLoopConfig | None:
    if wave.repair_loop is None:
        return None
    base = wave.repair_loop
    if not profile_validation:
        return base
    limit = profile_validation.get("retry_limit")
    if limit is None:
        return base
    return RepairLoopConfig(
        max_rounds=int(limit),
        stall_warning_rounds=base.stall_warning_rounds,
        scope=base.scope,
    )


def _repair_prompt_text(report: ValidationReport, formatted: str, round_no: int) -> str:
    lines = [formatted, "", f"Repair round: {round_no}"]
    for failure in report.failures:
        if failure.log_path:
            lines.append(f"Full log: {failure.log_path}")
            lines.append(truncate_for_prompt(failure.output))
    return "\n".join(lines)


def _failure_signature(report: ValidationReport) -> str:
    parts: list[str] = []
    for failure in report.failures:
        tail = "\n".join((failure.output or "").splitlines()[-20:])
        parts.append(
            f"{failure.step.profile_id}:{failure.step.command_name}:"
            f"{failure.exit_code}:{tail}"
        )
    digest = hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:16]
    return digest


def _emit_phase(
    on_phase: Callable[[PhaseChange], None] | None, event: PhaseChange
) -> None:
    if on_phase is not None:
        on_phase(event)


def _step_activity(
    on_phase: Callable[[PhaseChange], None] | None,
    step,
    round_no: int,
    profile_id: str | None,
) -> None:
    if on_phase is None:
        return
    detail = f"{step.command_name} ({step.profile_id})"
    if step.command:
        detail = f"{step.command_name} ({step.profile_id})"
    on_phase(
        PhaseChange(
            phase="testing",
            round=round_no,
            detail=detail,
            profile_id=profile_id or step.profile_id,
        )
    )


def _testing_detail(plan_factory, failed_profiles: set[str] | None) -> str:
    try:
        plan = plan_factory(failed_profiles)
        names = ", ".join(
            f"{s.command_name} ({s.profile_id})" for s in plan[:4]
        )
        if len(plan) > 4:
            names += ", …"
        return names or "validation"
    except Exception:
        return "validation"


def _save_validation_state(
    session: Session,
    wave_id: str,
    round_no: int,
    phase: str,
    *,
    last_failures: str | None = None,
    profile_id: str | None = None,
) -> None:
    payload = {
        "round": round_no,
        "phase": phase,
    }
    if last_failures:
        payload["last_failures"] = last_failures
    if profile_id:
        runs = session.data.setdefault("profile_runs", {})
        entry = runs.setdefault(profile_id, {})
        waves = entry.setdefault("waves", {})
        waves.setdefault(wave_id, {})["validation"] = payload
    else:
        waves = session.data.setdefault("waves", {})
        waves.setdefault(wave_id, {})["validation"] = payload
