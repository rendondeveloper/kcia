"""Builtin Flutter/Dart profile engineering guardrails from sessions/20261229T194739Z."""

from __future__ import annotations

import filecmp
import shutil
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from agent_builder.profiles.commands import resolve_commands
from agent_builder.profiles.inheritance import resolve_inheritance
from agent_builder.profiles.loader import load_registry
from agent_builder.profiles.schema import Manifest
from agent_builder.waves.definitions import get_wave
from agent_builder.waves.prompts import build_prompt_with_stats
from agent_builder.waves.repair_loop import RepairLoopOutcome, run_repair_loop
from agent_builder.waves.session import Session
from agent_builder.waves.validation import ValidationFailure, ValidationReport, ValidationStep

ROOT = Path(__file__).resolve().parents[1]
CP = ROOT / "control-plane" / "profiles"
MOBILE_UI = CP / "mobile-flutter" / "references" / "ui.md"
WEB_UI = CP / "web-flutter" / "references" / "ui.md"
DART_CORE = CP / "_dart-core"
FIXTURES = ROOT / "tests" / "fixtures" / "repos"
CLI_BIN = ROOT / ".venv" / "bin" / "agent_builder"


@pytest.fixture(scope="module")
def registry():
    return load_registry(ROOT)


def test_dart_core_rule_flags_compact(registry) -> None:
    rules = resolve_inheritance("_dart-core", registry).rules
    assert rules["require_zero_analyzer_issues"] is True
    assert rules["forbid_todo_comments"] is True
    assert rules["forbid_lint_suppressions"] is True
    assert rules["forbid_manual_generated_file_edits"] is True
    assert "require_freezed_over_equatable" not in rules


def test_dart_analyze_uses_fatal_infos(registry, tmp_path: Path) -> None:
    for profile_id in ("_dart-core", "backend-dart"):
        resolved = resolve_inheritance(profile_id, registry)
        cmds = resolve_commands(resolved, None, registry.profiles[profile_id].root, tmp_path)
        assert "--fatal-infos" in cmds["lint"]
        assert "--fatal-infos" in cmds["verify"]


def test_dart_core_scoped_verify_uses_fatal_infos(registry, tmp_path: Path) -> None:
    resolved = resolve_inheritance("_dart-core", registry)
    scoped = resolved.validation.get("scoped_commands") or {}
    assert "--fatal-infos" in scoped["verify"].format(test_files="test/foo_test.dart")


def test_mobile_and_web_share_identical_ui_reference() -> None:
    assert MOBILE_UI.is_file() and WEB_UI.is_file()
    assert filecmp.cmp(MOBILE_UI, WEB_UI, shallow=False)


def test_flutter_profiles_register_ui_with_coding_tag(registry) -> None:
    for profile_id in ("mobile-flutter", "web-flutter"):
        resolved = resolve_inheritance(profile_id, registry)
        ui_refs = [r for r in resolved.references if r.path.name == "ui.md"]
        assert len(ui_refs) == 1
        assert "coding" in ui_refs[0].tags


def test_implementation_prompt_includes_architecture_and_ui(tmp_path: Path) -> None:
    repo = tmp_path / "flutter_mobile"
    shutil.copytree(FIXTURES / "flutter_mobile", repo)
    subprocess.run(
        [str(CLI_BIN), "init", "--yes", "--path", str(repo)],
        check=True,
        capture_output=True,
    )
    session = Session.create(
        repo,
        text="new settings screen",
        mode="prompt",
        active_profiles=["mobile-flutter"],
    )
    prompt, _ = build_prompt_with_stats(get_wave("implementation"), session)
    assert "Follow clean architecture" in prompt
    assert "Design system first" in prompt


def test_implementation_wave_repair_loop_max_rounds_is_five() -> None:
    wave = get_wave("implementation")
    assert wave.repair_loop is not None
    assert wave.repair_loop.max_rounds == 5


def test_validation_reference_states_five_repair_rounds() -> None:
    text = (DART_CORE / "references" / "validation.md").read_text(encoding="utf-8")
    assert "five" in text.lower() or "5 repair" in text.lower()


def test_testing_reference_covers_tdd_coverage_and_limits() -> None:
    text = (DART_CORE / "references" / "testing.md").read_text(encoding="utf-8")
    lower = text.lower()
    assert "before" in lower and "production code" in lower
    assert "100%" in text or "100 %" in text
    assert "max+1" in text or "one above" in lower
    assert "max-1" in text or "one below" in lower


def test_repair_loop_stops_at_max_rounds_from_wave_config(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".git").mkdir()
    session = Session.create(repo, text="x", mode="prompt")
    wave = get_wave("implementation")
    assert wave.repair_loop is not None
    config = wave.repair_loop
    manifest = Manifest.model_validate({"schema_version": 2, "profiles": []})

    def plan_factory(_failed):
        return [ValidationStep("p", Path("/tmp"), "lint", "false")]

    def always_fail(*args, **kwargs):
        step = ValidationStep("p", Path("/tmp"), "lint", "false")
        return ValidationReport(
            success=False,
            failures=[ValidationFailure(step=step, exit_code=1, output="fail")],
        )

    repair = MagicMock(return_value=object())
    with patch("agent_builder.waves.repair_loop.run_validation", side_effect=always_fail):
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
    assert not outcome.success
    assert repair.call_count == 5