"""Wave execution."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import threading
from typing import Callable

from agent_builder.config import ResolvedAgent, resolve_agents
from agent_builder.execution.coordinator import ExecutionCoordinator
from agent_builder.execution.models import AgentTarget
from agent_builder.execution.routing import RoutingPolicy
from agent_builder.providers.base import ProviderAdapter, RunRequest
from agent_builder.providers.catalog import load_catalog
from agent_builder.providers.events import StreamEvent
from agent_builder.providers.registry import get_adapter
from agent_builder.providers.runner import run_provider
from agent_builder.mcp.config import (
    CURSOR_CONFIG,
    OPENCODE_CONFIG,
    allowed_tools_for_role,
    render_claude_config,
    servers_for_role,
)
from agent_builder.waves.blocked import (
    detect_blocked,
    format_premature_block_retry,
    should_honour_block,
)
from agent_builder.waves.definitions import WaveDefinition, get_wave, load_waves
from agent_builder.waves.prompts import build_prompt, build_prompt_with_stats
from agent_builder.waves.session import Session, context_dir, load_manifest, runs_dir
from agent_builder.waves.progress import PhaseChange
from agent_builder.waves.repair_loop import effective_repair_config, run_repair_loop
from agent_builder.waves.validation import (
    build_validation_plan,
    empty_suite_retry_message,
    format_validation_failures,
    matches_empty_suite,
    run_validation,
)
from agent_builder.waves.plan_execution import (
    ExecutionBlockError,
    ProfileExecution,
    execution_batches,
    parse_execution_block,
    parse_integration_checklist,
    validate_disjoint_roots,
    validate_execution_against_manifest,
    validate_execution_dependencies,
    validate_plan_execution,
)


_MULTI_PROFILE_WAVES = {"implementation", "documentation-final"}
# Re-plan attempts when `analysis` writes an execution block the runner would
# later reject; failing here keeps the error ahead of the implementation gate.
_EXECUTION_BLOCK_RETRIES = 2


@dataclass
class WaveResult:
    wave_id: str
    status: str
    output_path: str | None = None
    error: str | None = None
    prompt_path: str | None = None


ProviderRunner = Callable[..., object]


def _run_agent_request(
    agent: ResolvedAgent,
    make_request: Callable[[AgentTarget, ProviderAdapter], RunRequest],
    *,
    operation_id: str,
    runner: ProviderRunner,
    on_event: Callable[[StreamEvent], None] | None,
    should_cancel: Callable[[], bool] | None,
) -> object:
    return ExecutionCoordinator(
        policy=RoutingPolicy(automatic=agent.automatic),
        runner=runner,
    ).run(
        agent,
        make_request,
        operation_id=operation_id,
        on_event_for_target=lambda _target: on_event,
        should_cancel=should_cancel,
    ).result


class WaveBlocked(Exception):
    """Raised when a wave reports it cannot proceed without an answer.

    Distinct from a failure: the work done so far is kept, and the wave is
    resumed with `agent_builder work answer`.
    """

    def __init__(
        self,
        wave: WaveDefinition,
        reason: str,
        output_path: Path | None,
        *,
        profile_id: str | None = None,
        tool_calls: int = 0,
    ) -> None:
        self.wave = wave
        self.reason = reason
        self.output_path = output_path
        self.profile_id = profile_id
        self.tool_calls = tool_calls
        super().__init__(f"wave '{wave.id}' is blocked: {reason}")


class WaveCancelled(Exception):
    """Raised when the user interrupts a running wave.

    Not a failure: the provider is stopped, nothing is written, and the wave goes
    back to `pending` so `agent_builder work` picks it up again from the start.
    """

    def __init__(self, wave: WaveDefinition) -> None:
        self.wave = wave
        super().__init__(f"wave '{wave.id}' was cancelled")


class ApprovalRequired(Exception):
    """Raised instead of running a wave that a human has not approved yet.

    Not a failure: the wave stays pending so `agent_builder work` resumes it once
    `agent_builder work approve` records the decision.
    """

    def __init__(self, wave: WaveDefinition, document: Path | None) -> None:
        self.wave = wave
        self.document = document
        super().__init__(f"wave '{wave.id}' requires approval")


@dataclass
class _Usage:
    """Token and tool-call totals across every provider call made by one wave."""

    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    tool_calls: int = 0
    calls: int = 0

    def add(self, result: object) -> None:
        self.input_tokens += int(getattr(result, "input_tokens", 0) or 0)
        self.output_tokens += int(getattr(result, "output_tokens", 0) or 0)
        self.cached_tokens += int(getattr(result, "cached_tokens", 0) or 0)
        self.tool_calls += int(getattr(result, "tool_calls", 0) or 0)
        self.calls += 1

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens


def next_pending_wave(session: Session) -> WaveDefinition | None:
    for wave in load_waves():
        if session.wave_status(wave.id) == "pending":
            return wave
    return None


def find_blocked_wave(session: Session) -> WaveDefinition | None:
    return next(
        (wave for wave in load_waves() if session.wave_status(wave.id) == "blocked"),
        None,
    )


def retry_wave(
    session: Session,
    wave_id: str,
    *,
    on_event: Callable[[StreamEvent], None] | None = None,
    on_wave_start: Callable[..., None] | None = None,
    on_phase: Callable[[PhaseChange], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> WaveResult:
    session.set_wave_status(wave_id, "pending")
    session.save()
    return run_wave(
        wave_id,
        session,
        force=True,
        on_event=on_event,
        on_wave_start=on_wave_start,
        on_phase=on_phase,
        should_cancel=should_cancel,
    )


def check_requires(session: Session, wave: WaveDefinition, *, force: bool = False) -> None:
    if force:
        return
    missing = [
        required
        for required in wave.requires
        if session.wave_status(required) != "completed"
    ]
    if missing:
        raise RuntimeError(
            f"wave '{wave.id}' requires completed waves: {', '.join(missing)}"
        )


def check_agents_ready(repo_root: Path | None) -> list[str]:
    """Problems that would stop a run, for every configured role.

    Checked up front because the builder's provider is not exercised until the
    fourth wave: without this, three planner waves burn tokens before a missing
    or logged-out `cursor-agent` surfaces.
    """
    from agent_builder.providers.base import AuthStatus

    problems: list[str] = []
    catalog = load_catalog()
    agents = resolve_agents(repo_root)
    checked: dict[str, AuthStatus] = {}

    for role, agent in agents.items():
        entry = catalog.get(agent.provider)
        if entry is None:
            problems.append(f"{role}: unknown provider `{agent.provider}`")
            continue

        if agent.provider not in checked:
            adapter = get_adapter(agent.provider)
            checked[agent.provider] = (
                AuthStatus.NOT_INSTALLED if adapter.locate() is None else adapter.check_auth()
            )
        status = checked[agent.provider]

        if status is AuthStatus.NOT_INSTALLED:
            problems.append(
                f"{role} needs `{agent.provider}`, which is not installed. {entry.install_hint}"
            )
        elif status is AuthStatus.NOT_AUTHENTICATED:
            problems.append(
                f"{role} needs `{agent.provider}`, which is not authenticated. {entry.auth_hint}"
            )
    return problems


def approval_document(session: Session, wave: WaveDefinition) -> Path | None:
    """The artifact a human reviews before approving this wave, if it exists."""
    if not wave.approval_shows:
        return None
    path = context_dir(session.repo_root) / wave.approval_shows
    return path if path.is_file() else None


def require_approval(session: Session, wave: WaveDefinition, *, skip: bool = False) -> None:
    if skip or not wave.requires_approval or session.is_approved(wave.id):
        return
    raise ApprovalRequired(wave, approval_document(session, wave))


def run_wave(
    wave_id: str,
    session: Session,
    *,
    force: bool = False,
    validation_error: str | None = None,
    provider_runner: ProviderRunner | None = None,
    on_event: Callable[[StreamEvent], None] | None = None,
    on_wave_start: Callable[..., None] | None = None,
    on_phase: Callable[[PhaseChange], None] | None = None,
    skip_approval: bool = False,
    should_cancel: Callable[[], bool] | None = None,
) -> WaveResult:
    wave = get_wave(wave_id)
    check_requires(session, wave, force=force)
    require_approval(session, wave, skip=skip_approval)

    if wave_id in _MULTI_PROFILE_WAVES:
        executions = _parse_plan_execution_or_empty(session)
        if executions:
            return _run_multi_profile_wave(
                wave_id,
                session,
                force=force,
                validation_error=validation_error,
                provider_runner=provider_runner,
                on_wave_start=on_wave_start,
                on_phase=on_phase,
                skip_approval=skip_approval,
                should_cancel=should_cancel,
                on_event=on_event,
            )

    session.clear_stale_lock()
    session.acquire_lock()

    started_at = _now_iso()
    attempts = int(session.waves.get(wave_id, {}).get("attempts", 0)) + 1
    session.set_wave_status(wave_id, "running", started_at=started_at, attempts=attempts)
    session.save()

    prompt_path: Path | None = None
    try:
        resolved_agents = resolve_agents(session.repo_root)
        agent = resolved_agents[wave.agent]
        catalog = load_catalog()
        if agent.provider not in catalog:
            raise RuntimeError(f"unknown provider '{agent.provider}'")

        adapter = get_adapter(agent.provider)
        executable = adapter.locate()
        if executable is None:
            entry = catalog[agent.provider]
            raise RuntimeError(
                f"provider '{agent.provider}' is not installed. {entry.install_hint}"
            )

        premature_block_retries = 0
        execution_block_retries = 0
        current_validation_error = validation_error
        usage = _Usage()
        runner = provider_runner or run_provider
        result = None

        while True:
            prompt, prompt_stats = build_prompt_with_stats(
                wave, session, validation_error=current_validation_error
            )
            if prompt_stats.dropped_tokens:
                dropped_count = sum(1 for section in prompt_stats.sections if section.dropped)
                print(
                    f"warning: dropped {dropped_count} reference(s) to fit the context budget",
                    flush=True,
                )
            prompt_path = _write_prompt_file(session, wave_id, attempts, prompt)

            def make_request(
                target: AgentTarget,
                target_adapter: ProviderAdapter,
            ) -> RunRequest:
                mcp_config = _render_mcp_config(session, wave, target.provider)
                mcp_tools = (
                    allowed_tools_for_role(session.repo_root, wave.agent)
                    if mcp_config
                    else None
                )
                return RunRequest(
                    prompt=prompt,
                    model=target.model,
                    mcp_config=mcp_config,
                    mcp_tools=mcp_tools,
                    allow_edits=wave.allow_edits,
                    stream=target_adapter.capabilities.supports_streaming,
                    workspace_dirs=[session.repo_root],
                    session_id=None,
                    resume=False,
                    effort=target.effort,
                    allowed_tools=None,
                    disallowed_tools=None,
                    cwd=session.repo_root,
                    edit_scope=wave.edit_scope or None,
                )

            if on_wave_start is not None and result is None:
                on_wave_start(wave, agent)

            result = _run_agent_request(
                agent,
                make_request,
                operation_id=f"wave:{wave_id}",
                runner=runner,
                on_event=on_event,
                should_cancel=should_cancel,
            )
            _raise_if_cancelled(wave, result)
            # A wave can invoke the provider several times (validation retries); the
            # token counts reported are the total for the wave, not just the last attempt.
            usage.add(result)

            # Checked before writing: a blocked response is a question, not the
            # artifact this wave produces. Writing it would put "BLOCKED: …" into
            # task.md or plan.md, which every later wave then reads as context.
            reason = detect_blocked(result.output_text)  # type: ignore[attr-defined]
            if reason:
                blocked_path = _write_blocked_response(
                    session, wave_id, attempts, result.output_text  # type: ignore[attr-defined]
                )
                attempt_tool_calls = int(getattr(result, "tool_calls", 0) or 0)
                if should_honour_block(attempt_tool_calls, premature_block_retries):
                    session.set_wave_status(
                        wave_id,
                        "blocked",
                        finished_at=_now_iso(),
                        blocked_reason=reason,
                        prompt_path=str(prompt_path) if prompt_path else None,
                    )
                    session.save()
                    raise WaveBlocked(
                        wave,
                        reason,
                        blocked_path,
                        tool_calls=attempt_tool_calls,
                    )
                premature_block_retries += 1
                attempts += 1
                current_validation_error = format_premature_block_retry(
                    reason, session.repo_root
                )
                session.set_wave_status(wave_id, "running", attempts=attempts)
                session.save()
                continue

            execution_error = _execution_block_error(wave, session, result.output_text)  # type: ignore[attr-defined]
            if execution_error:
                if execution_block_retries >= _EXECUTION_BLOCK_RETRIES:
                    raise RuntimeError(execution_error)
                execution_block_retries += 1
                attempts += 1
                current_validation_error = execution_error
                session.set_wave_status(wave_id, "running", attempts=attempts)
                session.save()
                continue

            break

        output_path = _write_wave_outputs(wave, session, result.output_text)  # type: ignore[attr-defined]

        if wave.validation == "required":
            _run_wave_validation(
                wave,
                session,
                agent,
                usage,
                attempts,
                wave_id,
                runner,
                on_event=on_event,
                should_cancel=should_cancel,
                on_phase=on_phase,
            )

        if wave_id == "implementation":
            profile_ids = session.data.get("active_profiles") or []
            _run_implementation_e2e_gate(
                session, wave, profile_ids, runner, on_phase=on_phase
            )

        finished_at = _now_iso()
        session.set_wave_status(
            wave_id,
            "completed",
            finished_at=finished_at,
            agent={
                "role": wave.agent,
                "provider": agent.provider,
                "model": agent.model,
            },
            output_path=str(output_path) if output_path else None,
            prompt_path=str(prompt_path),
            tokens=usage.total or None,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cached_tokens=usage.cached_tokens,
            tool_calls=usage.tool_calls,
            provider_calls=usage.calls,
        )
        session.save()
        return WaveResult(
            wave_id=wave_id,
            status="completed",
            output_path=str(output_path) if output_path else None,
            prompt_path=str(prompt_path),
        )
    except WaveBlocked:
        # Not a failure: the status and reason were already recorded.
        raise
    except WaveCancelled:
        # The user asked to stop. Reset to `pending` rather than `failed`: nothing
        # was written, so the wave is simply not started yet.
        session.set_wave_status(
            wave_id,
            "pending",
            cancelled_at=_now_iso(),
            prompt_path=str(prompt_path) if prompt_path else None,
        )
        session.save()
        raise
    except Exception as exc:
        session.set_wave_status(
            wave_id,
            "failed",
            finished_at=_now_iso(),
            error=str(exc),
            prompt_path=str(prompt_path) if prompt_path else None,
        )
        session.save()
        return WaveResult(wave_id=wave_id, status="failed", error=str(exc), prompt_path=str(prompt_path) if prompt_path else None)
    finally:
        session.release_lock()


def _workspace_dirs_for_profile(repo_root: Path, roots: list[str]) -> list[Path]:
    # We need both:
    # - the profile's source root(s) (where code edits happen)
    # - `.ai/` (so roles can read/edit task-plan context when required)
    #
    # `execution.roots` are expected to be manifest entries: commonly `<dir>/**`.
    # For now we map each `<dir>/**` to its `<dir>`.
    code_workspace: set[Path] = set()
    if not roots:
        code_workspace.add(repo_root)
        return [repo_root, repo_root / ".ai"]

    for root in roots:
        r = root.strip()
        if r in {".", "**"}:
            code_workspace.add(repo_root)
            continue
        if r.endswith("/**"):
            code_workspace.add(repo_root / r[: -len("/**")])
        else:
            # Unknown glob shape: be conservative and include repo_root.
            code_workspace.add(repo_root)

    # Keep `.ai/` last so our default `cwd` points at the code root.
    code_dirs = sorted(code_workspace)
    return [*code_dirs, repo_root / ".ai"]


def _execution_block_error(wave: WaveDefinition, session: Session, output_text: str) -> str | None:
    """Reason the plan's execution block would be rejected at implementation time."""
    if wave.id != "analysis":
        return None
    manifest = load_manifest(session.repo_root)
    if manifest is None:
        return None
    try:
        validate_plan_execution(output_text, manifest)
    except ExecutionBlockError as exc:
        return f"invalid execution block in plan.md: {exc}"
    from agent_builder.e2e.plan import (
        PlanE2eError,
        active_profile_ids_for_plan,
        validate_plan_e2e_for_profiles,
    )

    try:
        profile_ids = active_profile_ids_for_plan(session.repo_root, output_text)
        if not profile_ids:
            profile_ids = [entry.id for entry in manifest.profiles]
        validate_plan_e2e_for_profiles(output_text, session.repo_root, profile_ids)
    except PlanE2eError as exc:
        return f"invalid e2e section in plan.md: {exc}"
    return None


def _parse_plan_execution_or_empty(session: Session) -> list[ProfileExecution]:
    plan_path = context_dir(session.repo_root) / "plan.md"
    if not plan_path.is_file():
        return []
    plan_text = plan_path.read_text(encoding="utf-8")
    return parse_execution_block(plan_text)


def run_wave_for_profile(
    wave_id: str,
    session: Session,
    profile: ProfileExecution,
    *,
    force: bool,
    provider_runner: ProviderRunner | None,
    validation_error: str | None,
    on_event: Callable[[StreamEvent], None] | None,
    on_phase: Callable[[PhaseChange], None] | None,
    should_cancel: Callable[[], bool] | None,
    save_lock: threading.Lock,
) -> WaveResult:
    """Run a single profile instance of an execution wave.

    This is the same basic flow as `run_wave`, but:
    - prompt composition is restricted to one profile bundle
    - workspace/cwd are restricted to the profile's declared roots
    - statuses are recorded under `session.data["profile_runs"]`
    """
    wave = get_wave(wave_id)

    # Locking: allow parallel profile threads, but prevent re-entrancy for
    # the same `(wave_id, profile_id)` pair.
    with save_lock:
        session.clear_stale_lock()
        session.acquire_lock_for(wave_id=wave_id, profile_id=profile.profile_id)

    started_at = _now_iso()
    with save_lock:
        attempts = (
            int(
                (session.data.get("profile_runs") or {})
                .get(profile.profile_id, {})
                .get("waves", {})
                .get(wave_id, {})
                .get("attempts", 0)
            )
            + 1
        )
        session.set_profile_wave_status(
            profile.profile_id,
            wave_id,
            "running",
            started_at=started_at,
            attempts=attempts,
        )

    prompt_path: Path | None = None
    try:
        resolved_agents = resolve_agents(session.repo_root)
        agent = resolved_agents[wave.agent]
        catalog = load_catalog()
        if agent.provider not in catalog:
            raise RuntimeError(f"unknown provider '{agent.provider}'")

        adapter = get_adapter(agent.provider)
        executable = adapter.locate()
        if executable is None:
            entry = catalog[agent.provider]
            raise RuntimeError(
                f"provider '{agent.provider}' is not installed. {entry.install_hint}"
            )

        premature_block_retries = 0
        current_validation_error = validation_error
        runner = provider_runner or run_provider
        result = None

        while True:
            # Only show the bundle for the profile this thread is editing.
            prompt, _ = build_prompt_with_stats(
                wave,
                session,
                validation_error=current_validation_error,
                active_profile_ids_override=[profile.profile_id],
            )

            prompt_path = _write_prompt_file(
                session, f"{wave_id}-{profile.profile_id}", attempts, prompt
            )

            workspace_dirs = _workspace_dirs_for_profile(session.repo_root, profile.roots)
            cwd = workspace_dirs[0]

            def make_request(
                target: AgentTarget,
                target_adapter: ProviderAdapter,
            ) -> RunRequest:
                mcp_config = _render_mcp_config(session, wave, target.provider)
                mcp_tools = (
                    allowed_tools_for_role(session.repo_root, wave.agent)
                    if mcp_config
                    else None
                )
                return RunRequest(
                    prompt=prompt,
                    model=target.model,
                    mcp_config=mcp_config,
                    mcp_tools=mcp_tools,
                    allow_edits=wave.allow_edits,
                    stream=target_adapter.capabilities.supports_streaming,
                    workspace_dirs=workspace_dirs,
                    session_id=None,
                    resume=False,
                    effort=target.effort,
                    allowed_tools=None,
                    disallowed_tools=None,
                    cwd=cwd,
                    edit_scope=wave.edit_scope or None,
                )

            result = _run_agent_request(
                agent,
                make_request,
                operation_id=f"wave:{wave_id}:{profile.profile_id}",
                runner=runner,
                on_event=on_event,
                should_cancel=should_cancel,
            )
            _raise_if_cancelled(wave, result)

            reason = detect_blocked(result.output_text)  # type: ignore[attr-defined]
            if reason:
                attempt_tool_calls = int(getattr(result, "tool_calls", 0) or 0)
                blocked_output = _write_blocked_response(
                    session,
                    f"{wave_id}-{profile.profile_id}",
                    attempts,
                    result.output_text,  # type: ignore[attr-defined]
                )
                if should_honour_block(attempt_tool_calls, premature_block_retries):
                    with save_lock:
                        session.set_profile_wave_status(
                            profile.profile_id,
                            wave_id,
                            "blocked",
                            finished_at=_now_iso(),
                            blocked_reason=reason,
                            prompt_path=str(prompt_path) if prompt_path else None,
                        )
                        session.save()
                    raise WaveBlocked(
                        wave,
                        reason,
                        blocked_output,
                        profile_id=profile.profile_id,
                        tool_calls=attempt_tool_calls,
                    )
                premature_block_retries += 1
                attempts += 1
                current_validation_error = format_premature_block_retry(
                    reason, session.repo_root
                )
                with save_lock:
                    session.set_profile_wave_status(
                        profile.profile_id,
                        wave_id,
                        "running",
                        attempts=attempts,
                    )
                    session.save()
                continue

            break

        output_path = _write_wave_outputs_profile(
            wave=wave,
            session=session,
            profile_id=profile.profile_id,
            output_text=result.output_text,  # type: ignore[attr-defined]
            wave_id=wave_id,
        )

        # Validation (implementation wave) is performed per-profile so failures
        # remain isolated.
        if wave.validation == "required":
            profile_usage = _Usage()
            _run_wave_validation(
                wave,
                session,
                agent,
                profile_usage,
                attempts,
                wave_id,
                runner,
                on_event=on_event,
                should_cancel=should_cancel,
                on_phase=on_phase,
                profile_id=profile.profile_id,
                active_profile_ids_override=[profile.profile_id],
                workspace_dirs=workspace_dirs,
                cwd=cwd,
                save_lock=save_lock,
                output_writer=lambda text: _write_wave_outputs_profile(
                    wave=wave,
                    session=session,
                    profile_id=profile.profile_id,
                    output_text=text,
                    wave_id=wave_id,
                ),
            )

        with save_lock:
            session.set_profile_wave_status(
                profile.profile_id,
                wave_id,
                "completed",
                finished_at=_now_iso(),
                output_path=str(output_path) if output_path else None,
                prompt_path=str(prompt_path) if prompt_path else None,
            )
            session.save()

        return WaveResult(
            wave_id=wave_id,
            status="completed",
            output_path=str(output_path) if output_path else None,
            prompt_path=str(prompt_path) if prompt_path else None,
        )
    except WaveBlocked:
        raise
    except Exception as exc:
        with save_lock:
            session.set_profile_wave_status(
                profile.profile_id,
                wave_id,
                "failed",
                finished_at=_now_iso(),
                error=str(exc),
                prompt_path=str(prompt_path) if prompt_path else None,
            )
            session.save()
        return WaveResult(
            wave_id=wave_id,
            status="failed",
            error=str(exc),
            prompt_path=str(prompt_path) if prompt_path else None,
        )
    finally:
        with save_lock:
            session.release_lock_for(wave_id=wave_id, profile_id=profile.profile_id)


def _write_wave_outputs_profile(
    *,
    wave: WaveDefinition,
    session: Session,
    profile_id: str,
    output_text: str,
    wave_id: str,
) -> Path | None:
    if not output_text.strip():
        return None
    if not wave.writes:
        return None
    primary = wave.writes[0]
    target = session.repo_root / primary
    if wave_id == "documentation-final":
        # Avoid concurrent writers by using profile-specific files, merged
        # at the end of the parent wave.
        target = target.with_name(f"milestones-{profile_id}.md")
    target.parent.mkdir(parents=True, exist_ok=True)
    if not wave.allow_edits or not _context_exists(target):
        target.write_text(output_text, encoding="utf-8")
    return target


def _merge_documentation_final_milestones(
    session: Session, profile_ids: list[str]
) -> Path | None:
    context = context_dir(session.repo_root)
    main = context / "milestones.md"
    chunks: list[str] = []
    for pid in profile_ids:
        chunk_path = context / f"milestones-{pid}.md"
        if not chunk_path.is_file():
            continue
        chunks.append(f"## Profile: {pid}\n\n{chunk_path.read_text(encoding='utf-8').strip()}\n")
    if not chunks:
        return None
    main.write_text("\n\n".join(chunks) + "\n", encoding="utf-8")
    return main


def _run_integration_check(
    session: Session,
    *,
    provider_runner: ProviderRunner | None,
    on_event: Callable[[StreamEvent], None] | None,
    should_cancel: Callable[[], bool] | None,
    before_run: Callable[[], None] | None = None,
) -> Path | None:
    """Run a single cross-profile integration check when plan.md declares one."""
    plan_path = context_dir(session.repo_root) / "plan.md"
    if not plan_path.is_file():
        return None
    plan_text = plan_path.read_text(encoding="utf-8")
    checklist = parse_integration_checklist(plan_text)
    if not checklist:
        return None

    wave = replace(
        get_wave("documentation-final"),
        prompt_template="integration-check.md.j2",
        reference_tags=(),
    )
    resolved_agents = resolve_agents(session.repo_root)
    agent = resolved_agents[wave.agent]
    catalog = load_catalog()
    if agent.provider not in catalog:
        raise RuntimeError(f"unknown provider '{agent.provider}'")

    adapter = get_adapter(agent.provider)
    executable = adapter.locate()
    if executable is None:
        entry = catalog[agent.provider]
        raise RuntimeError(
            f"provider '{agent.provider}' is not installed. {entry.install_hint}"
        )

    plan_context = (
        f"{plan_text.strip()}\n\n"
        "## Integration checklist (focus)\n\n"
        f"{checklist}\n"
    )
    prompt, _ = build_prompt_with_stats(
        wave,
        session,
        plan_context_override=plan_context,
    )
    prompt_path = _write_prompt_file(session, "integration-check", 1, prompt)

    repo_root = session.repo_root

    def make_request(target: AgentTarget, target_adapter: ProviderAdapter) -> RunRequest:
        mcp_config = _render_mcp_config(session, wave, target.provider)
        mcp_tools = (
            allowed_tools_for_role(session.repo_root, wave.agent)
            if mcp_config
            else None
        )
        return RunRequest(
            prompt=prompt,
            model=target.model,
            mcp_config=mcp_config,
            mcp_tools=mcp_tools,
            allow_edits=wave.allow_edits,
            stream=target_adapter.capabilities.supports_streaming,
            workspace_dirs=[repo_root / ".ai", repo_root],
            session_id=None,
            resume=False,
            effort=target.effort,
            allowed_tools=None,
            disallowed_tools=None,
            cwd=repo_root,
            edit_scope=wave.edit_scope or None,
        )

    if before_run is not None:
        before_run()

    runner = provider_runner or run_provider
    result = _run_agent_request(
        agent,
        make_request,
        operation_id="wave:integration-check",
        runner=runner,
        on_event=on_event,
        should_cancel=should_cancel,
    )
    _raise_if_cancelled(wave, result)

    output_text = getattr(result, "output_text", "") or ""
    if not output_text.strip():
        return None

    target = context_dir(session.repo_root) / "integration-check.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(output_text, encoding="utf-8")
    return target


def _call_on_wave_start(
    callback: Callable[..., None] | None,
    wave: WaveDefinition,
    agent: ResolvedAgent,
    profile_ids: list[str] | None = None,
) -> None:
    if callback is None:
        return
    if profile_ids is None:
        callback(wave, agent)
        return
    try:
        callback(wave, agent, profile_ids)
    except TypeError:
        callback(wave, agent)


def _on_event_for_profile(
    profile_id: str,
    on_event: Callable[[StreamEvent], None] | None,
) -> Callable[[StreamEvent], None] | None:
    """Attach `profile_id` to each event without rewriting payload fields.

    Parallel builders share a progress reporter; the reporter routes by this
    attribute so `ToolCallStart.name` / file paths stay clean for logs.
    """
    if on_event is None:
        return None

    def handle(event: StreamEvent) -> None:
        try:
            event = replace(event)
        except TypeError:
            pass
        event.profile_id = profile_id
        on_event(event)

    return handle


def _run_multi_profile_wave(
    wave_id: str,
    session: Session,
    *,
    force: bool,
    validation_error: str | None,
    provider_runner: ProviderRunner | None,
    on_wave_start: Callable[..., None] | None,
    on_phase: Callable[[PhaseChange], None] | None,
    skip_approval: bool,
    should_cancel: Callable[[], bool] | None,
    on_event: Callable[[StreamEvent], None] | None,
) -> WaveResult:
    executions = _parse_plan_execution_or_empty(session)
    if not executions:
        raise RuntimeError(
            f"missing execution block in plan.md for multi-profile wave {wave_id!r}"
        )

    manifest = load_manifest(session.repo_root)
    if manifest is None:
        raise RuntimeError("manifest required for multi-profile execution but missing; run `agent_builder init`")

    validate_execution_against_manifest(executions, manifest)
    validate_disjoint_roots(executions)
    validate_execution_dependencies(executions)

    batches = execution_batches(executions)

    wave = get_wave(wave_id)
    agent = resolve_agents(session.repo_root)[wave.agent]

    # Shared lock to serialize session json writes across profile threads.
    save_lock = threading.Lock()
    profile_ids = [e.profile_id for e in executions]
    failed_or_blocked_ids: set[str] = set()

    def _mark_skipped(profile_id: str, reason: str) -> None:
        with save_lock:
            session.set_profile_wave_status(
                profile_id,
                wave_id,
                "skipped",
                finished_at=_now_iso(),
                skip_reason=reason,
            )

    # Run in dependency-ordered batches; profiles within a batch stay parallel.
    blocked: list[WaveBlocked] = []
    results: list[WaveResult] = []
    max_workers = max((len(batch) for batch in batches), default=1)
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        for batch in batches:
            to_run: list[ProfileExecution] = []
            for exec_entry in batch:
                blocked_deps = [
                    dep
                    for dep in exec_entry.depends_on
                    if dep in failed_or_blocked_ids
                ]
                if blocked_deps:
                    reason = (
                        "dependency failed or blocked: "
                        + ", ".join(blocked_deps)
                    )
                    _mark_skipped(exec_entry.profile_id, reason)
                    results.append(
                        WaveResult(
                            wave_id=wave_id,
                            status="skipped",
                            error=reason,
                        )
                    )
                    continue
                to_run.append(exec_entry)

            if to_run:
                _call_on_wave_start(
                    on_wave_start,
                    wave,
                    agent,
                    [entry.profile_id for entry in to_run],
                )

            futures: list[tuple[ProfileExecution, object]] = []
            for exec_entry in to_run:
                futures.append(
                    (
                        exec_entry,
                        pool.submit(
                            run_wave_for_profile,
                            wave_id,
                            session,
                            exec_entry,
                            force=force,
                            provider_runner=provider_runner,
                            validation_error=validation_error,
                            on_event=_on_event_for_profile(
                                exec_entry.profile_id, on_event
                            ),
                            on_phase=on_phase,
                            should_cancel=should_cancel,
                            save_lock=save_lock,
                        ),
                    )
                )

            for exec_entry, fut in futures:
                try:
                    result = fut.result()
                    results.append(result)
                    if result.status != "completed":
                        failed_or_blocked_ids.add(exec_entry.profile_id)
                except WaveBlocked as exc:
                    blocked.append(exc)
                    if exc.profile_id:
                        failed_or_blocked_ids.add(exc.profile_id)

    if blocked:
        first = blocked[0]
        # Mark the overall wave as blocked so the CLI stops and asks for input.
        session.set_wave_status(
            wave_id,
            "blocked",
            blocked_reason=first.reason,
            blocked_profile_id=first.profile_id,
        )
        session.save()
        raise first

    if wave_id == "implementation" and not any(r.status != "completed" for r in results):
        gate_runner = provider_runner or run_provider
        _run_implementation_e2e_gate(
            session, wave, profile_ids, gate_runner, on_phase=on_phase
        )

    any_failed = any(r.status != "completed" for r in results)
    if any_failed:
        # Keep the mixed profile state in `profile_runs`; overall is failed so
        # the CLI exits non-zero and the user can retry.
        session.set_wave_status(
            wave_id,
            "failed",
            error=next((r.error for r in results if r.error), None),
        )
        session.save()
        return WaveResult(
            wave_id=wave_id,
            status="failed",
            error=next((r.error for r in results if r.error), None),
        )

    # Completed: documentation-final needs a merge into the single expected
    # output file.
    output_path: Path | None = None
    if wave_id == "documentation-final":
        output_path = _merge_documentation_final_milestones(session, profile_ids)
        _run_integration_check(
            session,
            provider_runner=provider_runner,
            on_event=on_event,
            should_cancel=should_cancel,
            before_run=(
                (lambda: _call_on_wave_start(on_wave_start, wave, agent))
                if on_wave_start is not None
                else None
            ),
        )

    session.set_wave_status(
        wave_id,
        "completed",
        output_path=str(output_path) if output_path else None,
    )
    session.save()
    return WaveResult(
        wave_id=wave_id,
        status="completed",
        output_path=str(output_path) if output_path else None,
    )


def _raise_if_cancelled(wave: WaveDefinition, result: object) -> None:
    if getattr(result, "cancel_reason", None) == "cancelled by user":
        raise WaveCancelled(wave)


def run_waves_until(
    session: Session,
    target_wave_id: str | None = None,
    *,
    force: bool = False,
    provider_runner: ProviderRunner | None = None,
    on_event: Callable[[StreamEvent], None] | None = None,
    on_wave_start: Callable[..., None] | None = None,
    skip_approval: bool = False,
) -> list[WaveResult]:
    results: list[WaveResult] = []
    for wave in load_waves():
        if session.wave_status(wave.id) == "completed":
            continue
        if session.wave_status(wave.id) == "skipped":
            continue
        result = run_wave(
            wave.id,
            session,
            force=force,
            provider_runner=provider_runner,
            on_event=on_event,
            on_wave_start=on_wave_start,
            skip_approval=skip_approval,
        )
        results.append(result)
        if result.status != "completed":
            break
        if target_wave_id and wave.id == target_wave_id:
            break
    return results


def _render_mcp_config(session: Session, wave: WaveDefinition, provider: str) -> Path | None:
    """The MCP config this wave's role may use, or None when it has no servers.

    Only Claude Code accepts a per-invocation config, so that is where the role
    gating is enforced. Cursor reads `.cursor/mcp.json` for the whole repository
    and OpenCode reads `opencode.json`; the returned path there only signals that
    servers exist (OpenCode has no per-run MCP flag).
    """
    entries = servers_for_role(session.repo_root, wave.agent)
    if not entries:
        return None
    if provider == "claude":
        destination = runs_dir(session.repo_root) / f"mcp-{wave.agent}.json"
        return render_claude_config(session.repo_root, wave.agent, destination)
    if provider == "opencode":
        return session.repo_root / OPENCODE_CONFIG
    return session.repo_root / CURSOR_CONFIG


def _write_blocked_response(
    session: Session, wave_id: str, attempt: int, output_text: str
) -> Path:
    """Keep the full response next to its prompt, out of the context files."""
    path = runs_dir(session.repo_root) / f"{wave_id}-{attempt:02d}.blocked.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(output_text, encoding="utf-8")
    return path


def _write_prompt_file(session: Session, wave_id: str, attempt: int, prompt: str) -> Path:
    path = runs_dir(session.repo_root) / f"{wave_id}-{attempt:02d}.prompt.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(prompt, encoding="utf-8")
    return path


def _write_wave_outputs(wave: WaveDefinition, session: Session, output_text: str) -> Path | None:
    if not output_text.strip():
        return None
    if not wave.writes:
        return None
    primary = wave.writes[0]
    target = session.repo_root / primary
    target.parent.mkdir(parents=True, exist_ok=True)
    if not wave.allow_edits or not _context_exists(target):
        target.write_text(output_text, encoding="utf-8")
    return target


def _context_exists(path: Path) -> bool:
    return path.is_file() and path.read_text(encoding="utf-8").strip() != ""


def _format_validation_failures(report: object) -> str:
    return format_validation_failures(report)  # type: ignore[arg-type]


def _run_wave_validation(
    wave: WaveDefinition,
    session: Session,
    agent: ResolvedAgent,
    usage: _Usage,
    attempts: int,
    wave_id: str,
    runner: ProviderRunner,
    *,
    on_event: Callable[[StreamEvent], None] | None,
    should_cancel: Callable[[], bool] | None,
    on_phase: Callable[[PhaseChange], None] | None,
    profile_id: str | None = None,
    active_profile_ids_override: list[str] | None = None,
    workspace_dirs: list[Path] | None = None,
    cwd: Path | None = None,
    save_lock: threading.Lock | None = None,
    output_writer: Callable[[str], Path | None] | None = None,
) -> None:
    from agent_builder.profiles.inheritance import resolve_inheritance
    from agent_builder.profiles.loader import load_registry

    manifest = load_manifest(session.repo_root)
    if manifest is None:
        raise RuntimeError("manifest required for validation but missing; run `agent_builder init`")

    scope = wave.repair_loop.scope if wave.repair_loop else "all"
    profile_validation: dict | None = None
    if profile_id:
        registry = load_registry(session.repo_root)
        if profile_id in registry.profiles:
            profile_validation = resolve_inheritance(profile_id, registry).validation

    repair_config = effective_repair_config(wave, profile_validation)
    only_profiles = {profile_id} if profile_id else None
    work_dirs = workspace_dirs or [session.repo_root]
    work_cwd = cwd or session.repo_root

    def plan_factory(failed_profiles: set[str] | None) -> list:
        plan = build_validation_plan(
            session,
            manifest,
            touched=[session.repo_root],
            repo_root=session.repo_root,
            scope=scope,
            only_profiles=only_profiles,
        )
        if failed_profiles:
            plan = [step for step in plan if step.profile_id in failed_profiles]
        return plan

    def repair(error_text: str, round_no: int) -> object:
        retry_prompt, _ = build_prompt_with_stats(
            wave,
            session,
            validation_error=error_text,
            active_profile_ids_override=active_profile_ids_override,
            repair_round=round_no,
        )
        prompt_key = f"{wave_id}-{profile_id}" if profile_id else wave_id
        if save_lock:
            with save_lock:
                _write_prompt_file(session, prompt_key, attempts, retry_prompt)
        else:
            _write_prompt_file(session, prompt_key, attempts, retry_prompt)

        def make_retry_request(
            target: AgentTarget,
            target_adapter: ProviderAdapter,
        ) -> RunRequest:
            mcp_config = _render_mcp_config(session, wave, target.provider)
            mcp_tools = (
                allowed_tools_for_role(session.repo_root, wave.agent)
                if mcp_config
                else None
            )
            return RunRequest(
                prompt=retry_prompt,
                model=target.model,
                mcp_config=mcp_config,
                mcp_tools=mcp_tools,
                allow_edits=wave.allow_edits,
                stream=target_adapter.capabilities.supports_streaming,
                workspace_dirs=work_dirs,
                session_id=None,
                resume=False,
                effort=target.effort,
                allowed_tools=None,
                disallowed_tools=None,
                cwd=work_cwd,
                edit_scope=wave.edit_scope or None,
            )

        op = (
            f"wave:{wave_id}:{profile_id}:validation"
            if profile_id
            else f"wave:{wave_id}:validation"
        )
        repair_result = _run_agent_request(
            agent,
            make_retry_request,
            operation_id=op,
            runner=runner,
            on_event=on_event,
            should_cancel=should_cancel,
        )
        _raise_if_cancelled(wave, repair_result)
        text = getattr(repair_result, "output_text", "") or ""
        if output_writer is not None:
            output_writer(text)
        else:
            _write_wave_outputs(wave, session, text)
        return repair_result

    if repair_config:
        outcome = run_repair_loop(
            wave=wave,
            session=session,
            manifest=manifest,
            config=repair_config,
            plan_factory=plan_factory,
            repair=repair,
            on_phase=on_phase,
            should_cancel=should_cancel,
            only_profiles=only_profiles,
            profile_id=profile_id,
            accumulate_usage=usage.add,
        )
        if outcome.last_error == "cancelled" or (should_cancel and should_cancel()):
            raise WaveCancelled(wave)
        if not outcome.success:
            raise RuntimeError(outcome.last_error or "validation failed")
        return

    plan = plan_factory(None)
    report = run_validation(
        plan,
        retry_limit=1,
        only_profiles=only_profiles,
        should_cancel=should_cancel,
    )
    if should_cancel and should_cancel():
        raise WaveCancelled(wave)
    if not report.success:
        raise RuntimeError(format_validation_failures(report))


def _run_implementation_e2e_gate(
    session: Session,
    wave: WaveDefinition,
    profile_ids: list[str],
    runner: object,
    *,
    on_phase: Callable[[PhaseChange], None] | None,
) -> None:
    from agent_builder.e2e.devices import E2eEnvironmentError
    from agent_builder.e2e.gate import MAX_E2E_REPAIR_ROUNDS, profiles_needing_e2e_gate, run_task_e2e_gate

    targets = profiles_needing_e2e_gate(session.repo_root, profile_ids)
    if not targets:
        return

    agent = resolve_agents(session.repo_root)[wave.agent]
    e2e_round = 0
    while True:
        try:
            for profile_id in targets:
                if on_phase is not None:
                    on_phase(
                        PhaseChange(
                            phase="testing",
                            round=e2e_round + 1,
                            detail=f"maestro e2e ({profile_id})",
                            profile_id=profile_id,
                        )
                    )
                run_task_e2e_gate(session.repo_root, profile_id)
            return
        except E2eEnvironmentError as exc:
            raise RuntimeError(str(exc)) from exc
        except RuntimeError as exc:
            if e2e_round >= MAX_E2E_REPAIR_ROUNDS:
                raise
            e2e_round += 1
            error_text = str(exc)
            if on_phase is not None:
                on_phase(
                    PhaseChange(
                        phase="repairing",
                        round=e2e_round,
                        detail="builder fixing Maestro E2E failure(s)",
                    )
                )
            retry_prompt, _ = build_prompt_with_stats(
                wave,
                session,
                validation_error=error_text,
                repair_round=e2e_round,
            )
            _write_prompt_file(session, f"{wave.id}-e2e", e2e_round, retry_prompt)
            manifest = load_manifest(session.repo_root)
            if manifest is None:
                raise
            _run_wave_validation(
                wave,
                session,
                agent,
                _Usage(),
                e2e_round,
                wave.id,
                runner,  # type: ignore[arg-type]
                on_phase=on_phase,
            )
            continue


def _now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
