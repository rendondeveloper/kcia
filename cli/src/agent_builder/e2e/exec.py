"""Injectable subprocess runner for E2E (real commands vs test fakes)."""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from typing import Callable, Sequence


@dataclass
class CommandResult:
    exit_code: int
    stdout: str
    stderr: str


CommandRunner = Callable[[Sequence[str], dict[str, str] | None, float | None], CommandResult]

_DEFAULT_RUNNER: CommandRunner | None = None


def set_command_runner(runner: CommandRunner | None) -> None:
    global _DEFAULT_RUNNER
    _DEFAULT_RUNNER = runner


def run_command(
    argv: Sequence[str],
    *,
    env: dict[str, str] | None = None,
    timeout: float | None = None,
    cwd: str | None = None,
) -> CommandResult:
    runner = _DEFAULT_RUNNER
    if runner is not None:
        merged = {**os.environ, **(env or {})}
        return runner(list(argv), merged, timeout)

    completed = subprocess.run(
        list(argv),
        capture_output=True,
        text=True,
        env={**os.environ, **(env or {})} if env else None,
        timeout=timeout,
        cwd=cwd,
        check=False,
    )
    return CommandResult(
        exit_code=completed.returncode,
        stdout=completed.stdout or "",
        stderr=completed.stderr or "",
    )