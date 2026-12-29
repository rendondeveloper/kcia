"""Builtin `python` profile — detection, commands, validation, and wave references."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from agent_builder.profiles.commands import resolve_commands
from agent_builder.profiles.detector import detect
from agent_builder.profiles.inheritance import resolve_inheritance
from agent_builder.profiles.loader import load_registry
from agent_builder.profiles.schema import Manifest
from agent_builder.waves.definitions import get_wave
from agent_builder.waves.prompts import build_prompt_with_stats
from agent_builder.waves.session import Session
from agent_builder.waves.validation import (
    ValidationStep,
    _render_verify_command,
    build_validation_plan,
    matches_empty_suite,
)
from agent_builder.waves.validation import ValidationFailure, ValidationReport, format_validation_failures

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "repos"
CLI_BIN = ROOT / ".venv" / "bin" / "agent_builder"


@pytest.fixture(scope="module")
def registry():
    return load_registry(ROOT)


def _repo(name: str, tmp_path: Path) -> Path:
    target = tmp_path / name
    shutil.copytree(FIXTURES / name, target)
    return target


def _commands(registry, repo: Path) -> dict[str, str]:
    resolved = resolve_inheritance("python", registry)
    return resolve_commands(resolved, None, registry.profiles["python"].root, repo)


def test_detect_python_app_high(registry, tmp_path: Path) -> None:
    repo = _repo("python_app", tmp_path)
    hits = detect(repo, registry)
    assert ("python", ".", "high") in [(h.profile_id, str(h.root), h.confidence) for h in hits]


def test_detect_python_nested(registry, tmp_path: Path) -> None:
    repo = _repo("python_nested", tmp_path)
    hits = detect(repo, registry)
    roots = {str(h.root) for h in hits if h.profile_id == "python"}
    assert "services/worker" in roots


def test_detect_python_legacy_medium(registry, tmp_path: Path) -> None:
    repo = _repo("python_legacy", tmp_path)
    hits = detect(repo, registry)
    assert any(h.profile_id == "python" and h.confidence == "medium" for h in hits)


def test_no_python_hit_in_dart_fixture(registry) -> None:
    repo = FIXTURES / "dart_server"
    hits = detect(repo, registry)
    assert all(h.profile_id != "python" for h in hits)


def test_no_python_hit_in_node_fixture(registry) -> None:
    repo = FIXTURES / "react_app"
    hits = detect(repo, registry)
    assert all(h.profile_id != "python" for h in hits)


def test_commands_use_venv_when_present(registry, tmp_path: Path) -> None:
    repo = _repo("python_app", tmp_path)
    commands = _commands(registry, repo)
    assert commands["test"] == ".venv/bin/python -m pytest"
    assert "ruff check" in commands["lint"]
    assert commands["typecheck"] == "mypy ."


def test_commands_use_uv_when_lock_present(registry, tmp_path: Path) -> None:
    repo = _repo("python_uv", tmp_path)
    commands = _commands(registry, repo)
    assert commands["test"] == "uv run python -m pytest"
    assert commands["install"] == "uv sync"


def test_commands_legacy_requirements(registry, tmp_path: Path) -> None:
    repo = _repo("python_legacy", tmp_path)
    commands = _commands(registry, repo)
    assert commands["test"] == "python -m pytest"
    assert "lint" not in commands


def test_empty_suite_signature_matches_pytest() -> None:
    resolved = resolve_inheritance("python", load_registry(ROOT))
    signature = resolved.validation["no_tests_signature"]
    step = ValidationStep(
        "python",
        Path("/tmp/pkg"),
        "test",
        "python -m pytest",
        empty_suite_signature=signature,
    )
    failure = ValidationFailure(
        step=step,
        exit_code=5,
        output="collected 0 items\n\n============================ no tests ran in 0.01s ================",
    )
    assert matches_empty_suite(failure)
    text = format_validation_failures(ValidationReport(success=False, failures=[failure]))
    assert "No test suite exists yet for profile python" in text


def test_validation_plan_never_includes_dart(registry, tmp_path: Path) -> None:
    repo = _repo("python_app", tmp_path)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    manifest = {
        "schema_version": 2,
        "project": {"name": "app", "default_profile": "python"},
        "profiles": [{"id": "python", "roots": ["**"], "commands": {}}],
        "dependencies": [],
    }
    (repo / ".ai").mkdir(parents=True)
    (repo / ".ai" / "manifest.yaml").write_text(
        yaml.safe_dump(manifest, sort_keys=False),
        encoding="utf-8",
    )
    session = Session.create(
        repo,
        text="change",
        mode="prompt",
        active_profiles=["python"],
    )
    plan = build_validation_plan(
        session,
        Manifest.model_validate(manifest),
        touched=[repo / "src"],
        repo_root=repo,
        scope="changed",
    )
    commands = [step.command for step in plan if step.command]
    assert commands
    assert all("dart" not in command for command in commands)


def test_scoped_verify_without_lint_omits_dart_analyze(tmp_path: Path) -> None:
    cwd = tmp_path / "pkg"
    cwd.mkdir()
    test_file = cwd / "tests" / "unit" / "test_sample.py"
    test_file.parent.mkdir(parents=True)
    test_file.write_text("def test_ok(): pass\n", encoding="utf-8")
    commands = {"test": "python -m pytest"}
    rendered = _render_verify_command(
        "python -m pytest {test_files} && lint-tail",
        commands,
        [test_file],
        cwd,
    )
    assert rendered == "python -m pytest tests/unit/test_sample.py"
    assert "dart" not in rendered


def test_analysis_and_implementation_include_security_reference(tmp_path: Path) -> None:
    repo = _repo("python_app", tmp_path)
    subprocess.run([str(CLI_BIN), "init", "--yes", "--path", str(repo)], check=True, capture_output=True)
    session = Session.create(
        repo,
        text="harden auth",
        mode="prompt",
        active_profiles=["python"],
    )
    needle = "Never use `pickle` with untrusted data."
    analysis_prompt, _ = build_prompt_with_stats(get_wave("analysis"), session)
    implementation_prompt, _ = build_prompt_with_stats(get_wave("implementation"), session)
    assert needle in analysis_prompt
    assert needle in implementation_prompt


def test_project_facts_list_python_dependencies(tmp_path: Path) -> None:
    from agent_builder.project_index import build_project_facts

    repo = _repo("python_app", tmp_path)
    facts = build_project_facts(repo, name="app", layout="single")
    assert "Python project" in facts
    assert "httpx" in facts
    assert "pytest" in facts
    assert "Toolchain:" not in facts


def test_project_facts_report_uv_toolchain(tmp_path: Path) -> None:
    from agent_builder.project_index import build_project_facts

    repo = _repo("python_uv", tmp_path)
    facts = build_project_facts(repo, name="uvapp", layout="single")
    assert "Toolchain: uv." in facts