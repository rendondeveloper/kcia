"""Staged multi-profile wave execution."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from agent_builder.providers.base import RunResult
from agent_builder.waves.runner import run_wave
from agent_builder.waves.session import Session, context_dir

ROOT = Path(__file__).resolve().parents[1]
CLI_BIN = ROOT / ".venv" / "bin" / "agent_builder"
MELOS_FIXTURE = ROOT / "tests" / "fixtures" / "repos" / "melos_mono"


@pytest.fixture()
def multi_profile_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "melos_mono"
    shutil.copytree(MELOS_FIXTURE, repo)
    result = subprocess.run(
        [str(CLI_BIN), "init", "--yes", "--path", str(repo)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return repo


def _write_plan(repo: Path, *, with_checklist: bool = False) -> None:
    checklist = ""
    if with_checklist:
        checklist = """
## Integration checklist

- backend-dart exposes `orderId` in the orders response
- mobile-flutter parses `orderId`
"""
    plan = f"""# Plan

Implement orders across backend and mobile.
{checklist}
```yaml
execution:
  profiles:
    - id: backend-dart
      roots: ["packages/api/**"]
      summary: "add orders endpoint"
    - id: mobile-flutter
      roots: ["packages/app_mobile/**"]
      summary: "consume orders endpoint"
      depends_on: [backend-dart]
    - id: web-flutter
      roots: ["packages/app_web/**"]
      summary: "unrelated web tweak"
```
"""
    context = context_dir(repo)
    context.mkdir(parents=True, exist_ok=True)
    (context / "plan.md").write_text(plan, encoding="utf-8")


def _ready_session(repo: Path) -> Session:
    session = Session.create(repo, text="implement orders", mode="prompt")
    for wave_id in ("understanding", "analysis", "documentation-init", "implementation"):
        session.set_wave_status(wave_id, "completed")
    session.save()
    return Session.load(repo)


def test_staged_execution_runs_backend_before_mobile(multi_profile_repo: Path) -> None:
    _write_plan(multi_profile_repo)
    session = _ready_session(multi_profile_repo)
    order: list[str] = []

    def runner(_adapter, req, **_kwargs):
        if "Profile bundle: backend-dart" in req.prompt:
            order.append("backend-dart")
        elif "Profile bundle: mobile-flutter" in req.prompt:
            order.append("mobile-flutter")
        elif "Profile bundle: web-flutter" in req.prompt:
            order.append("web-flutter")
        return RunResult(output_text="# done\n", exit_code=0)

    result = run_wave(
        "documentation-final",
        session,
        force=True,
        provider_runner=runner,
        skip_approval=True,
    )
    assert result.status == "completed"
    assert order.index("backend-dart") < order.index("mobile-flutter")
    assert "web-flutter" in order


def test_failed_dependency_skips_dependent_but_runs_unrelated(
    multi_profile_repo: Path,
) -> None:
    _write_plan(multi_profile_repo)
    session = _ready_session(multi_profile_repo)

    def runner(_adapter, req, **_kwargs):
        if "Profile bundle: backend-dart" in req.prompt:
            raise RuntimeError("backend failed")
        return RunResult(output_text="# done\n", exit_code=0)

    result = run_wave(
        "documentation-final",
        session,
        force=True,
        provider_runner=runner,
        skip_approval=True,
    )
    assert result.status == "failed"

    reloaded = Session.load(multi_profile_repo)
    mobile = reloaded.data["profile_runs"]["mobile-flutter"]["waves"]["documentation-final"]
    web = reloaded.data["profile_runs"]["web-flutter"]["waves"]["documentation-final"]
    assert mobile["status"] == "skipped"
    assert "backend-dart" in mobile["skip_reason"]
    assert web["status"] == "completed"


def test_integration_check_runs_after_merge(multi_profile_repo: Path) -> None:
    _write_plan(multi_profile_repo, with_checklist=True)
    session = _ready_session(multi_profile_repo)
    calls: list[str] = []

    def runner(_adapter, req, **_kwargs):
        if "integration check" in req.prompt.lower():
            calls.append("integration-check")
            return RunResult(
                output_text="## Integration check\n\n### orderId\n**Result:** PASS\n",
                exit_code=0,
            )
        calls.append("profile")
        return RunResult(output_text="# milestones\n", exit_code=0)

    started: list = []
    result = run_wave(
        "documentation-final",
        session,
        force=True,
        provider_runner=runner,
        skip_approval=True,
        on_wave_start=lambda wave, agent, profile_ids=None: started.append(profile_ids),
    )
    assert result.status == "completed"
    assert calls[-1] == "integration-check"
    assert len(started) == 3
    assert set(started[0]) == {"backend-dart", "web-flutter"}
    assert started[1] == ["mobile-flutter"]
    assert started[-1] is None
    integration = context_dir(multi_profile_repo) / "integration-check.md"
    assert integration.is_file()
    assert "PASS" in integration.read_text(encoding="utf-8")


def _session_ready_for_implementation(repo: Path) -> Session:
    session = Session.create(repo, text="implement orders", mode="prompt")
    for wave_id in ("understanding", "analysis", "documentation-init"):
        session.set_wave_status(wave_id, "completed")
    session.save()
    return Session.load(repo)


def _write_single_profile_plan(repo: Path) -> None:
    plan = """# Plan

Implement orders on the backend.

```yaml
execution:
  profiles:
    - id: backend-dart
      roots: ["packages/api/**"]
      summary: "add orders endpoint"
```
"""
    context = context_dir(repo)
    context.mkdir(parents=True, exist_ok=True)
    (context / "plan.md").write_text(plan, encoding="utf-8")


def _emit_read_and_finish(_adapter, req, *, on_event=None):
    assert on_event is not None, "multi-profile runs must forward on_event"
    from agent_builder.providers.events import ToolCallStart

    on_event(ToolCallStart(name="Read", input_preview="lib/main.dart"))
    return RunResult(output_text="# done\n", exit_code=0)


def test_multi_profile_implementation_forwards_progress(
    multi_profile_repo: Path, monkeypatch
) -> None:
    from agent_builder.providers.events import ToolCallStart
    from agent_builder.waves.validation import ValidationReport

    monkeypatch.setattr(
        "agent_builder.waves.runner._run_wave_validation",
        lambda *args, **kwargs: None,
    )
    _write_plan(multi_profile_repo)
    session = _session_ready_for_implementation(multi_profile_repo)
    seen: list = []
    started: list = []

    result = run_wave(
        "implementation",
        session,
        force=True,
        provider_runner=_emit_read_and_finish,
        skip_approval=True,
        on_event=seen.append,
        on_wave_start=lambda wave, agent, profile_ids=None: started.append(
            (wave.id, tuple(profile_ids or ()))
        ),
    )

    assert result.status == "completed"
    assert [item[0] for item in started] == ["implementation", "implementation"]
    assert set(started[0][1]) == {"backend-dart", "web-flutter"}
    assert started[1][1] == ("mobile-flutter",)
    assert seen
    assert all(isinstance(event, ToolCallStart) for event in seen)
    assert {event.name for event in seen} == {"Read"}
    assert {event.profile_id for event in seen} == {
        "backend-dart",
        "mobile-flutter",
        "web-flutter",
    }


def test_single_profile_execution_block_forwards_progress(
    multi_profile_repo: Path, monkeypatch
) -> None:
    from agent_builder.providers.events import ToolCallStart
    from agent_builder.waves.validation import ValidationReport

    monkeypatch.setattr(
        "agent_builder.waves.runner._run_wave_validation",
        lambda *args, **kwargs: None,
    )
    _write_single_profile_plan(multi_profile_repo)
    session = _session_ready_for_implementation(multi_profile_repo)
    seen: list = []
    started: list = []

    result = run_wave(
        "implementation",
        session,
        force=True,
        provider_runner=_emit_read_and_finish,
        skip_approval=True,
        on_event=seen.append,
        on_wave_start=lambda wave, agent, profile_ids=None: started.append(
            (wave.id, tuple(profile_ids or ()))
        ),
    )

    assert result.status == "completed"
    assert started == [("implementation", ("backend-dart",))]
    assert len(seen) == 1
    assert isinstance(seen[0], ToolCallStart)
    assert seen[0].name == "Read"
    assert seen[0].profile_id == "backend-dart"


def _plan_with_roots(roots: str) -> str:
    return f"""# Plan

Scope the API change.

```yaml
execution:
  profiles:
    - id: backend-dart
      roots: {roots}
      summary: "api change"
```
"""


def _analysis_session(repo: Path) -> Session:
    session = Session.create(repo, text="change the api", mode="prompt")
    session.set_wave_status("understanding", "completed")
    session.save()
    return Session.load(repo)


def test_analysis_replans_when_execution_block_is_invalid(multi_profile_repo: Path) -> None:
    session = _analysis_session(multi_profile_repo)
    prompts: list[str] = []
    outputs = [
        _plan_with_roots('["somewhere/else/**"]'),
        _plan_with_roots('["packages/api/lib/**"]'),
    ]

    def runner(_adapter, req, **_kwargs):
        prompts.append(req.prompt)
        return RunResult(output_text=outputs[len(prompts) - 1], exit_code=0)

    result = run_wave("analysis", session, force=True, provider_runner=runner, skip_approval=True)

    assert result.status == "completed"
    assert len(prompts) == 2
    assert "invalid execution block" in prompts[1]
    assert "somewhere/else/**" in prompts[1]
    plan = (context_dir(multi_profile_repo) / "plan.md").read_text(encoding="utf-8")
    assert "packages/api/lib/**" in plan


def test_analysis_fails_before_approval_when_execution_block_stays_invalid(
    multi_profile_repo: Path,
) -> None:
    session = _analysis_session(multi_profile_repo)
    calls: list[str] = []

    def runner(_adapter, req, **_kwargs):
        calls.append(req.prompt)
        return RunResult(output_text=_plan_with_roots('["somewhere/else/**"]'), exit_code=0)

    result = run_wave("analysis", session, force=True, provider_runner=runner, skip_approval=True)

    assert result.status == "failed"
    assert len(calls) == 3
    assert "invalid execution block" in (result.error or "")
    assert Session.load(multi_profile_repo).wave_status("analysis") == "failed"
