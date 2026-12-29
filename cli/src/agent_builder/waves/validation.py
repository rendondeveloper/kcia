"""Multi-profile validation planning and execution."""

from __future__ import annotations

import os
import shlex
import signal
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import pathspec

from agent_builder.profiles.commands import resolve_commands
from agent_builder.profiles.inheritance import resolve_inheritance
from agent_builder.profiles.loader import load_registry
from agent_builder.profiles.resolver import resolve_for_task
from agent_builder.profiles.schema import Manifest
from agent_builder.waves.changes import (
    changed_files,
    declared_test_paths,
    filter_test_files,
)
from agent_builder.waves.plan_metadata import load as load_plan_metadata
from agent_builder.waves.session import Session

COMMAND_ORDER = {"lint": 0, "test": 1, "verify": 2, "build": 3, "codegen": 4, "install": 5}

LOG_TAIL_LINES = 200
LOG_TAIL_BYTES = 16 * 1024


@dataclass(frozen=True)
class ValidationStep:
    profile_id: str
    cwd: Path
    command_name: str
    command: str
    empty_suite_signature: dict[str, Any] | None = field(default=None, compare=False)
    skipped: bool = field(default=False, compare=False)
    skip_label: str = field(default="", compare=False)
    synthetic_failure: str | None = field(default=None, compare=False)


@dataclass
class ValidationFailure:
    step: ValidationStep
    exit_code: int
    output: str
    log_path: Path | None = None


@dataclass
class ValidationReport:
    success: bool
    failures: list[ValidationFailure] = field(default_factory=list)
    passed_profiles: set[str] = field(default_factory=set)
    skipped_steps: list[ValidationStep] = field(default_factory=list)


def build_validation_plan(
    session: Session,
    manifest: Manifest,
    touched: list[Path],
    *,
    repo_root: Path,
    scope: str = "changed",
    only_profiles: set[str] | None = None,
) -> list[ValidationStep]:
    registry = load_registry(repo_root)
    profile_ids = session.data.get("active_profiles") or []
    if not profile_ids:
        profile_ids = resolve_for_task(touched, manifest, repo_root)

    for dep in manifest.dependencies:
        source = dep.get("source", "")
        triggers = dep.get("triggers_validation_of", [])
        spec = pathspec.PathSpec.from_lines("gitwildmatch", [source])
        for path in touched:
            rel = path.resolve().relative_to(repo_root).as_posix()
            if spec.match_file(rel):
                for profile_id in triggers:
                    if profile_id not in profile_ids:
                        profile_ids.append(profile_id)

    plan_metadata = load_plan_metadata(repo_root)
    declared_tests = (
        plan_metadata.affected_files.get("tests", []) if plan_metadata else []
    )
    repo_changes = changed_files(repo_root) if scope == "changed" else []

    steps: list[ValidationStep] = []
    seen: set[tuple[str, str]] = set()

    for profile_id in profile_ids:
        if only_profiles is not None and profile_id not in only_profiles:
            continue
        if profile_id not in registry.profiles:
            continue
        loaded = registry.profiles[profile_id]
        resolved = resolve_inheritance(profile_id, registry)
        manifest_entry = next(
            (entry for entry in manifest.profiles if entry.id == profile_id),
            None,
        )
        roots = manifest_entry.roots if manifest_entry else ["."]
        cwd = _profile_cwd(repo_root, roots)
        commands = resolve_commands(resolved, manifest_entry, loaded.root, cwd)

        validation = resolved.validation
        required = validation.get("required_commands", [])
        signature = validation.get("no_tests_signature")
        scoped_commands = validation.get("scoped_commands") or {}
        test_globs = validation.get("test_file_globs") or []

        test_scope: list[Path] = []
        if scope == "changed" and scoped_commands:
            test_scope = filter_test_files(
                repo_changes, repo_root, roots, test_globs
            )
            test_scope.extend(
                declared_test_paths(
                    repo_root, manifest, profile_id, declared_tests
                )
            )
            test_scope = _dedupe_paths(test_scope)

        for rel in declared_tests:
            path = repo_root / rel
            if path.is_file():
                continue
            try:
                rel_posix = path.relative_to(repo_root.resolve()).as_posix()
            except ValueError:
                continue
            if not pathspec.PathSpec.from_lines("gitwildmatch", roots).match_file(
                rel_posix
            ):
                continue
            key = (str(cwd), f"missing-test:{rel}")
            if key in seen:
                continue
            seen.add(key)
            steps.append(
                ValidationStep(
                    profile_id=profile_id,
                    cwd=cwd,
                    command_name="test",
                    command="",
                    synthetic_failure=(
                        f"Plan declares test `{rel}` but the file does not exist yet "
                        f"for profile {profile_id}."
                    ),
                    empty_suite_signature=(
                        signature
                        if isinstance(signature, dict)
                        and signature.get("command") == "test"
                        else None
                    ),
                )
            )

        skip_test_phase = (
            scope == "changed"
            and bool(scoped_commands)
            and not test_scope
            and not declared_tests
        )

        for command_name in required:
            command = _command_for_step(
                command_name=command_name,
                commands=commands,
                scoped_commands=scoped_commands,
                scope=scope,
                test_scope=test_scope,
                skip_test_phase=skip_test_phase,
                cwd=cwd,
            )
            if command is None:
                if command_name == "test" and skip_test_phase:
                    key = (str(cwd), "test-skipped")
                    if key not in seen:
                        seen.add(key)
                        steps.append(
                            ValidationStep(
                                profile_id=profile_id,
                                cwd=cwd,
                                command_name="test",
                                command="",
                                skipped=True,
                                skip_label="no tests in scope — skipped",
                            )
                        )
                continue
            key = (str(cwd), command)
            if key in seen:
                continue
            seen.add(key)
            steps.append(
                ValidationStep(
                    profile_id=profile_id,
                    cwd=cwd,
                    command_name=command_name,
                    command=command,
                    empty_suite_signature=(
                        signature
                        if isinstance(signature, dict)
                        and signature.get("command") == command_name
                        else None
                    ),
                )
            )

    steps.sort(
        key=lambda step: (COMMAND_ORDER.get(step.command_name, 99), step.profile_id)
    )
    return steps


def run_validation(
    plan: list[ValidationStep],
    *,
    retry_limit: int = 1,
    only_profiles: set[str] | None = None,
    on_step_start: Callable[[ValidationStep], None] | None = None,
    on_step_end: Callable[[ValidationStep, bool], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
    log_dir: Path | None = None,
    round_no: int = 1,
    wave_id: str = "implementation",
) -> ValidationReport:
    report = ValidationReport(success=True)
    scheduled = [
        step
        for step in plan
        if only_profiles is None or step.profile_id in only_profiles
    ]
    passed_steps: set[ValidationStep] = set()
    pending = list(scheduled)

    for attempt in range(retry_limit):
        failures: list[ValidationFailure] = []
        for step in pending:
            if step in passed_steps:
                continue
            if step.skipped:
                report.skipped_steps.append(step)
                passed_steps.add(step)
                continue
            if should_cancel and should_cancel():
                report.success = False
                return report
            if on_step_start:
                on_step_start(step)
            if step.synthetic_failure:
                output = step.synthetic_failure
                failure = ValidationFailure(step=step, exit_code=1, output=output)
                failures.append(failure)
                if on_step_end:
                    on_step_end(step, False)
                continue
            ok, exit_code, output, log_path = _run_step(
                step,
                should_cancel=should_cancel,
                log_dir=log_dir,
                round_no=round_no,
                wave_id=wave_id,
            )
            if on_step_end:
                on_step_end(step, ok)
            if ok:
                passed_steps.add(step)
            else:
                failures.append(
                    ValidationFailure(
                        step=step,
                        exit_code=exit_code,
                        output=output,
                        log_path=log_path,
                    )
                )
        report.passed_profiles = _fully_passed_profiles(scheduled, passed_steps)
        if not failures:
            report.success = True
            report.failures = []
            return report
        report.success = False
        report.failures = failures
        pending = [failure.step for failure in failures]
        if attempt + 1 >= retry_limit:
            break

    return report


def truncate_for_prompt(text: str) -> str:
    if len(text.encode("utf-8")) <= LOG_TAIL_BYTES:
        lines = text.splitlines()
        if len(lines) <= LOG_TAIL_LINES:
            return text
        return "\n".join(lines[-LOG_TAIL_LINES:])
    encoded = text.encode("utf-8")
    tail = encoded[-LOG_TAIL_BYTES:].decode("utf-8", errors="replace")
    lines = tail.splitlines()
    if len(lines) > LOG_TAIL_LINES:
        tail = "\n".join(lines[-LOG_TAIL_LINES:])
    return tail


def matches_empty_suite(failure: ValidationFailure) -> bool:
    """Whether this failure is the profile's declared empty test-suite signal."""
    signature = failure.step.empty_suite_signature
    if not signature:
        return False
    if failure.exit_code != signature.get("exit_code"):
        return False
    output = failure.output or ""
    needles = signature.get("output_contains") or []
    return bool(needles) and all(needle in output for needle in needles)


def format_validation_failures(report: ValidationReport) -> str:
    lines = ["validation failed:"]
    for failure in report.failures:
        if matches_empty_suite(failure):
            lines.append(
                f"- profile {failure.step.profile_id} ({failure.step.command_name}): "
                f"{empty_suite_retry_message(failure)}"
            )
            continue
        lines.append(
            f"- profile {failure.step.profile_id} ({failure.step.command_name}): "
            f"exit {failure.exit_code}\n{failure.output}"
        )
    return "\n".join(lines)


def empty_suite_retry_message(failure: ValidationFailure) -> str:
    step = failure.step
    if step.synthetic_failure:
        return (
            f"No test suite exists yet for profile {step.profile_id} at {step.cwd} "
            "— create one covering the recent changes, then validation will re-run."
        )
    return (
        f"No test suite exists yet for profile {step.profile_id} at {step.cwd} "
        "— create one covering the recent changes, then validation will re-run."
    )


def _command_for_step(
    *,
    command_name: str,
    commands: dict[str, str],
    scoped_commands: dict[str, str],
    scope: str,
    test_scope: list[Path],
    skip_test_phase: bool,
    cwd: Path,
) -> str | None:
    if command_name == "lint":
        return commands.get("lint") or None

    use_scoped = scope == "changed" and scoped_commands
    if command_name == "test":
        if skip_test_phase:
            return None
        if use_scoped and "test" in scoped_commands:
            if not test_scope:
                return None
            return _render_test_command(commands, test_scope, cwd)
        return commands.get("test")

    if command_name == "verify":
        if use_scoped and "verify" in scoped_commands:
            if skip_test_phase:
                return commands.get("lint")
            if not test_scope:
                return commands.get("lint")
            return _render_verify_command(
                scoped_commands["verify"], commands, test_scope, cwd
            )
        return commands.get("verify")

    return commands.get(command_name)


def _render_test_command(
    commands: dict[str, str], test_scope: list[Path], cwd: Path
) -> str:
    base = commands.get("test", "dart test")
    files = _quoted_relative_files(test_scope, cwd)
    return f"{base} {files}".strip()


def _render_verify_command(
    template: str,
    commands: dict[str, str],
    test_scope: list[Path],
    cwd: Path,
) -> str:
    files = _quoted_relative_files(test_scope, cwd)
    test_part = _render_test_command(commands, test_scope, cwd)
    lint = commands.get("lint")
    if "&&" in template:
        if lint:
            return f"{test_part} && {lint}"
        return test_part
    return template.replace("{test_files}", files)


def _quoted_relative_files(files: list[Path], cwd: Path) -> str:
    parts: list[str] = []
    for path in files:
        try:
            rel = path.resolve().relative_to(cwd.resolve()).as_posix()
        except ValueError:
            rel = path.as_posix()
        parts.append(shlex.quote(rel))
    return " ".join(parts)


def _run_step(
    step: ValidationStep,
    *,
    should_cancel: Callable[[], bool] | None,
    log_dir: Path | None,
    round_no: int,
    wave_id: str,
) -> tuple[bool, int, str, Path | None]:
    log_path: Path | None = None
    proc = subprocess.Popen(
        step.command,
        shell=True,
        cwd=str(step.cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    chunks: list[str] = []
    try:
        while True:
            if should_cancel and should_cancel():
                _terminate_process_group(proc)
                return False, -1, "validation cancelled", log_path
            if proc.stdout is None:
                break
            line = proc.stdout.readline()
            if line:
                chunks.append(line)
                continue
            if proc.poll() is not None:
                break
            time.sleep(0.05)
        exit_code = proc.wait()
    except Exception:
        _terminate_process_group(proc)
        raise

    output = "".join(chunks).strip()
    if exit_code != 0 and log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        suffix = f"{wave_id}-{step.profile_id}" if step.profile_id else wave_id
        log_path = (
            log_dir
            / f"{suffix}-round{round_no}-{step.command_name}.log"
        )
        log_path.write_text(output, encoding="utf-8")
    return exit_code == 0, exit_code, output, log_path


def _terminate_process_group(proc: subprocess.Popen[str]) -> None:
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            proc.kill()


def _fully_passed_profiles(
    scheduled: list[ValidationStep], passed_steps: set[ValidationStep]
) -> set[str]:
    """Profiles whose every scheduled step passed."""
    by_profile: dict[str, list[ValidationStep]] = {}
    for step in scheduled:
        by_profile.setdefault(step.profile_id, []).append(step)
    return {
        profile_id
        for profile_id, steps in by_profile.items()
        if all(step in passed_steps for step in steps)
    }


def _profile_cwd(repo_root: Path, roots: list[str]) -> Path:
    if not roots:
        return repo_root
    root = roots[0]
    if root.endswith("/**"):
        root = root[:-3]
    if root in {".", "**"}:
        return repo_root
    return repo_root / root


def _dedupe_paths(paths: list[Path]) -> list[Path]:
    seen: set[str] = set()
    result: list[Path] = []
    for path in paths:
        key = str(path.resolve())
        if key in seen:
            continue
        seen.add(key)
        result.append(path)
    return result

