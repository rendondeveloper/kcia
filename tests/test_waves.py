"""Wave engine tests — Fase 3 acceptance criteria."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import yaml
from typer.testing import CliRunner

from agent_builder.main import app

from agent_builder.config import save_repo_agents
from agent_builder.providers.base import (
    ProviderCapabilities,
    ProviderFailure,
    ProviderFailureKind,
    RunResult,
)
from agent_builder.waves.definitions import load_waves
from agent_builder.waves.prompts import build_prompt
from agent_builder.waves.runner import check_requires, run_wave
from agent_builder.waves.validation import format_validation_failures
from agent_builder.waves.session import Session, classify_input, session_path
from agent_builder.waves.validation import (
    ValidationFailure,
    ValidationReport,
    ValidationStep,
    build_validation_plan,
    matches_empty_suite,
    run_validation,
)

ROOT = Path(__file__).resolve().parents[1]
CLI_BIN = ROOT / ".venv" / "bin" / "agent_builder"
MELOS_REPO = ROOT / "tests" / "fixtures" / "repos" / "melos_mono"
runner = CliRunner()


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".git").mkdir()
    return repo


def _mock_provider(*_args, **_kwargs) -> RunResult:
    return RunResult(output_text="# Task output\n\nProblem understood.\n", exit_code=0)


def _fake_adapter(provider: str):
    return SimpleNamespace(
        locate=lambda: f"/usr/bin/{provider}",
        capabilities=ProviderCapabilities(
            supports_streaming=True,
            supports_sessions=True,
            supports_effort=True,
            supports_tool_restriction=False,
            supports_mcp_config=False,
        ),
    )


def test_classify_input_prompt_mode_without_jira() -> None:
    assert classify_input("arregla el overflow", {}) == "prompt"


def test_classify_input_handles_non_dict_integrations() -> None:
    list_integrations = {
        "integrations": [{"path": "docs/jira.md", "description": "Jira setup"}]
    }
    assert classify_input("IP-116", list_integrations) == "prompt"
    assert classify_input("fix the overflow", list_integrations) == "prompt"

    assert classify_input("IP-116", {"integrations": "jira"}) == "prompt"
    assert classify_input("IP-116", {"integrations": {"jira": ["enabled"]}}) == "prompt"


def test_work_reports_execution_block_error_cleanly(git_repo: Path, monkeypatch) -> None:
    from agent_builder.waves.plan_execution import ExecutionBlockError

    monkeypatch.chdir(git_repo)
    Session.create(git_repo, text="implement orders", mode="prompt")

    message = "Overlapping execution roots for 'mobile-flutter' and 'backend-dart'"
    with (
        patch("agent_builder.commands.work.check_agents_ready", return_value=[]),
        patch(
            "agent_builder.commands.work.run_wave",
            side_effect=ExecutionBlockError(message),
        ),
    ):
        result = runner.invoke(app, ["work"])

    assert result.exit_code == 1, result.stdout
    assert message in result.stdout
    assert "Traceback" not in result.stdout


def test_work_creates_session_json(git_repo: Path, monkeypatch) -> None:
    monkeypatch.chdir(git_repo)
    with patch("agent_builder.commands.work._execute"):
        result = runner.invoke(app, ["work", "arregla el overflow"])
    assert result.exit_code == 0, result.stdout
    path = session_path(git_repo)
    assert path.is_file()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["task"]["mode"] == "prompt"
    assert data["task"]["prompt"] == "arregla el overflow"


def test_work_strips_prompt_whitespace_without_collapsing(git_repo: Path, monkeypatch) -> None:
    monkeypatch.chdir(git_repo)
    with patch("agent_builder.commands.work._execute"):
        result = runner.invoke(app, ["work", "  fix   the overflow  "])
    assert result.exit_code == 0, result.stdout
    data = json.loads(session_path(git_repo).read_text(encoding="utf-8"))
    assert data["task"]["prompt"] == "fix   the overflow"
    assert data["task"]["title"] == "fix   the overflow"


def test_work_reads_file(git_repo: Path, monkeypatch) -> None:
    monkeypatch.chdir(git_repo)
    spec = "# Spec\n\n---\n\n1. Keep lists\n2. Keep `cli/src/agent_builder/text.py`"
    path = git_repo / "spec.md"
    path.write_text(f"\n{spec}\n", encoding="utf-8")
    with patch("agent_builder.commands.work._execute"):
        result = runner.invoke(app, ["work", "--file", str(path)])
    assert result.exit_code == 0, result.stdout
    data = json.loads(session_path(git_repo).read_text(encoding="utf-8"))
    assert data["task"]["prompt"] == spec
    assert data["task"]["title"] == spec


def test_work_reads_stdin(git_repo: Path, monkeypatch) -> None:
    monkeypatch.chdir(git_repo)
    spec = "# Spec\n\nKeep blank lines."
    with patch("agent_builder.commands.work._execute"):
        result = runner.invoke(app, ["work", "--stdin"], input=f"\n{spec}\n")
    assert result.exit_code == 0, result.stdout
    data = json.loads(session_path(git_repo).read_text(encoding="utf-8"))
    assert data["task"]["prompt"] == spec


def test_work_rejects_file_and_positional(git_repo: Path, monkeypatch) -> None:
    monkeypatch.chdir(git_repo)
    path = git_repo / "spec.md"
    path.write_text("from file", encoding="utf-8")
    result = runner.invoke(app, ["work", "positional text", "--file", str(path)])
    assert result.exit_code == 1, result.stdout
    assert "Pass only one of" in result.stdout
    assert not session_path(git_repo).is_file()


def test_work_rejects_file_and_stdin(git_repo: Path, monkeypatch) -> None:
    monkeypatch.chdir(git_repo)
    path = git_repo / "spec.md"
    path.write_text("from file", encoding="utf-8")
    result = runner.invoke(
        app,
        ["work", "--file", str(path), "--stdin"],
        input="from stdin",
    )
    assert result.exit_code == 1, result.stdout
    assert "Pass only one of" in result.stdout
    assert not session_path(git_repo).is_file()


def test_work_whitespace_only_text_continues_active_session(
    git_repo: Path, monkeypatch
) -> None:
    monkeypatch.chdir(git_repo)
    result = runner.invoke(app, ["work", "  \t  "])
    assert result.exit_code == 1, result.stdout
    assert "No active task" in result.stdout
    assert not session_path(git_repo).is_file()


def test_work_list_shows_five_waves(git_repo: Path) -> None:
    Session.create(git_repo, text="demo task", mode="prompt")
    result = subprocess.run(
        [str(CLI_BIN), "work", "list"],
        capture_output=True,
        text=True,
        cwd=git_repo,
    )
    assert result.returncode == 0
    lines = [line for line in result.stdout.strip().splitlines() if line]
    assert len(lines) == 5
    assert "understanding" in result.stdout
    assert "implementation" in result.stdout


def test_wave_run_understanding_writes_task_md(git_repo: Path) -> None:
    Session.create(git_repo, text="fix bug", mode="prompt")
    wave = load_waves()[0]
    session = Session.load(git_repo)

    with patch("agent_builder.waves.runner.get_adapter") as mock_get_adapter:
        adapter = mock_get_adapter.return_value
        adapter.locate.return_value = "/usr/bin/true"
        adapter.capabilities.supports_streaming = False
        result = run_wave(
            wave.id,
            session,
            provider_runner=lambda *_a, **_k: RunResult(
                output_text="# Task\n\nScoped work.",
                exit_code=0,
            ),
        )

    assert result.status == "completed"
    task_md = git_repo / ".ai" / "context" / "task.md"
    assert task_md.is_file()
    assert "Scoped work" in task_md.read_text(encoding="utf-8")


def test_wave_falls_back_on_confirmed_quota_failure(git_repo: Path) -> None:
    Session.create(git_repo, text="fix bug", mode="prompt")
    save_repo_agents(
        git_repo,
        {
            "planner": {
                "primary": {"provider": "cursor", "model": "composer-2.5"},
                "fallbacks": [
                    {
                        "provider": "opencode",
                        "model": "opencode-go/glm-5.3",
                        "billing_profile": "opencode-go",
                    }
                ],
                "automatic": True,
            }
        },
    )
    session = Session.load(git_repo)
    captured_models: list[str] = []

    def runner_fn(_adapter, req, **_kwargs):
        captured_models.append(req.model)
        if req.model == "composer-2.5":
            return RunResult(
                output_text="",
                exit_code=1,
                provider_failure=ProviderFailure(
                    kind=ProviderFailureKind.QUOTA_EXHAUSTED,
                    message="quota exhausted",
                ),
            )
        return RunResult(output_text="# Task\n\nFallback scoped work.", exit_code=0)

    with (
        patch("agent_builder.waves.runner.get_adapter", side_effect=_fake_adapter),
        patch("agent_builder.execution.coordinator.get_adapter", side_effect=_fake_adapter),
    ):
        result = run_wave(
            "understanding",
            session,
            provider_runner=runner_fn,
        )

    assert result.status == "completed"
    assert captured_models == ["composer-2.5", "opencode-go/glm-5.3"]
    assert "Fallback scoped work" in (
        git_repo / ".ai" / "context" / "task.md"
    ).read_text(encoding="utf-8")


def test_wave_run_analysis_requires_understanding(git_repo: Path) -> None:
    Session.create(git_repo, text="fix bug", mode="prompt")
    session = Session.load(git_repo)
    with pytest.raises(RuntimeError, match="requires completed waves: understanding"):
        check_requires(session, load_waves()[1])


def test_implementation_prompt_includes_plan(git_repo: Path) -> None:
    Session.create(git_repo, text="fix bug", mode="prompt")
    session = Session.load(git_repo)
    context = git_repo / ".ai" / "context"
    context.mkdir(parents=True, exist_ok=True)
    (context / "plan.md").write_text("# Plan\n\nDo the thing.\n", encoding="utf-8")

    wave = next(w for w in load_waves() if w.id == "implementation")
    prompt = build_prompt(wave, session)
    assert "Do the thing." in prompt


def test_validation_plan_multi_profile_melos(git_repo: Path) -> None:
    manifest = {
        "schema_version": 2,
        "project": {"name": "melos", "default_profile": "backend-dart"},
        "profiles": [
            {
                "id": "mobile-flutter",
                "roots": ["packages/app_mobile/**"],
                "commands": {},
            },
            {
                "id": "backend-dart",
                "roots": ["packages/api/**"],
                "commands": {},
            },
        ],
        "dependencies": [],
    }
    (git_repo / ".ai").mkdir(parents=True)
    (git_repo / ".ai" / "manifest.yaml").write_text(
        yaml.safe_dump(manifest, sort_keys=False),
        encoding="utf-8",
    )
    session = Session.create(
        git_repo,
        text="change",
        mode="prompt",
        active_profiles=["mobile-flutter", "backend-dart"],
    )
    from agent_builder.profiles.schema import Manifest

    plan = build_validation_plan(
        session,
        Manifest.model_validate(manifest),
        touched=[git_repo / "packages"],
        repo_root=git_repo,
        scope="all",
    )
    profile_ids = {step.profile_id for step in plan}
    assert "mobile-flutter" in profile_ids
    assert "backend-dart" in profile_ids
    mobile_test = next(s for s in plan if s.profile_id == "mobile-flutter" and s.command_name == "test")
    backend_test = next(s for s in plan if s.profile_id == "backend-dart" and s.command_name == "test")
    assert "flutter test" in mobile_test.command
    assert "dart test" in backend_test.command


def test_validation_retries_only_failed_profile() -> None:
    plan = [
        ValidationStep("a", Path("/tmp"), "lint", "false"),
        ValidationStep("b", Path("/tmp"), "lint", "true"),
    ]
    exit_codes = [1, 0, 1]

    class _FakeStdout:
        def readline(self) -> str:
            return ""

    class _FakeProc:
        def __init__(self, returncode: int) -> None:
            self.returncode = returncode
            self.pid = 1000
            self.stdout = _FakeStdout()

        def poll(self) -> int | None:
            return self.returncode

        def wait(self) -> int:
            return self.returncode

    with patch(
        "agent_builder.waves.validation.subprocess.Popen",
        side_effect=[_FakeProc(code) for code in exit_codes],
    ) as mock_popen:
        report = run_validation(plan, retry_limit=2)
    assert not report.success
    assert report.failures[0].step.profile_id == "a"
    assert mock_popen.call_count == 3


def test_lock_blocks_second_acquire(git_repo: Path) -> None:
    session = Session.create(git_repo, text="x", mode="prompt")
    session.acquire_lock()
    with pytest.raises(RuntimeError, match="wave lock held by pid"):
        session.acquire_lock()
    session.release_lock()


def test_stale_lock_cleared_for_dead_pid(git_repo: Path) -> None:
    session = Session.create(git_repo, text="x", mode="prompt")
    session.data["lock"] = {"pid": 999999999, "acquired_at": "now"}
    session.save()
    assert not session.is_locked()


_EMPTY_SUITE = {
    "command": "test",
    "exit_code": 65,
    "output_contains": ["No test files were passed"],
}


def test_empty_suite_signature_matches_dart_test_output() -> None:
    step = ValidationStep(
        "backend-dart",
        Path("/tmp/pkg"),
        "test",
        "dart test",
        empty_suite_signature=_EMPTY_SUITE,
    )
    missing = ValidationFailure(
        step=step,
        exit_code=65,
        output='No test files were passed and the default "test/" directory doesn\'t exist.',
    )
    real_failure = ValidationFailure(
        step=step,
        exit_code=1,
        output="Expected: true\n  Actual: false",
    )
    assert matches_empty_suite(missing)
    assert not matches_empty_suite(real_failure)


def test_format_validation_failures_rewrites_empty_suite_as_scaffold_instruction() -> None:
    step = ValidationStep(
        "backend-dart",
        Path("/tmp/pkg"),
        "test",
        "dart test",
        empty_suite_signature=_EMPTY_SUITE,
    )
    report = ValidationReport(
        success=False,
        failures=[
            ValidationFailure(
                step=step,
                exit_code=65,
                output='No test files were passed and the default "test/" directory doesn\'t exist.',
            )
        ],
    )
    text = format_validation_failures(report)
    assert "No test suite exists yet for profile backend-dart" in text
    assert "create one covering the recent changes" in text
    assert "No test files were passed" not in text
