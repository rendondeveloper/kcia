"""Repair loop orchestration."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

from agent_builder.profiles.schema import Manifest
from agent_builder.waves.definitions import RepairLoopConfig, get_wave
from agent_builder.waves.repair_loop import RepairLoopOutcome, run_repair_loop
from agent_builder.waves.session import Session
from agent_builder.waves.validation import ValidationFailure, ValidationReport, ValidationStep


def test_repair_loop_passes_without_repair(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".git").mkdir()
    session = Session.create(repo, text="x", mode="prompt")
    wave = get_wave("implementation")
    manifest = Manifest.model_validate({"schema_version": 2, "profiles": []})
    config = RepairLoopConfig(max_rounds=None, stall_warning_rounds=3, scope="changed")

    def plan_factory(_failed):
        return [
            ValidationStep("p", Path("/tmp"), "lint", "true", skipped=True, skip_label="skip")
        ]

    repair = MagicMock()
    outcome = run_repair_loop(
        wave=wave,
        session=session,
        manifest=manifest,
        config=config,
        plan_factory=plan_factory,
        repair=repair,
        on_phase=None,
        should_cancel=None,
    )
    assert isinstance(outcome, RepairLoopOutcome)
    assert outcome.success
    repair.assert_not_called()


def test_repair_loop_retries_until_pass(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".git").mkdir()
    session = Session.create(repo, text="x", mode="prompt")
    wave = get_wave("implementation")
    manifest = Manifest.model_validate({"schema_version": 2, "profiles": []})
    config = RepairLoopConfig(max_rounds=None, stall_warning_rounds=99, scope="changed")
    calls = {"n": 0}

    def plan_factory(_failed):
        return [ValidationStep("p", Path("/tmp"), "lint", "false")]

    def fake_validation(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            step = ValidationStep("p", Path("/tmp"), "lint", "false")
            return ValidationReport(
                success=False,
                failures=[
                    ValidationFailure(step=step, exit_code=1, output="fail"),
                ],
            )
        return ValidationReport(success=True)

    repair = MagicMock(return_value=object())
    from unittest.mock import patch

    with patch("agent_builder.waves.repair_loop.run_validation", side_effect=fake_validation):
        outcome = run_repair_loop(
            wave=wave,
            session=session,
            manifest=manifest,
            config=config,
            plan_factory=plan_factory,
            repair=repair,
            on_phase=None,
            should_cancel=None,
        )
    assert outcome.success
    assert repair.call_count == 1
