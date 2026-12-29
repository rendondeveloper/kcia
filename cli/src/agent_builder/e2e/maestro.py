"""Invoke the Maestro CLI."""

from __future__ import annotations

import re
from pathlib import Path

from agent_builder.e2e.exec import run_command

_SECRET_RE = re.compile(r"(MAESTRO_[A-Z0-9_]+)=([^\s]+)")


def maestro_bin() -> str:
    from shutil import which

    path = which("maestro")
    if path is None:
        raise RuntimeError("maestro CLI not found on PATH")
    return path


def redact_secrets(text: str) -> str:
    return _SECRET_RE.sub(r"\1=***", text)


def check_syntax(flow: Path) -> None:
    result = run_command([maestro_bin(), "check-syntax", str(flow)])
    if result.exit_code != 0:
        raise RuntimeError(redact_secrets(result.stderr or result.stdout))


def run_flow(
    flow: Path,
    *,
    device_id: str,
    platform: str,
    junit_path: Path,
    timeout: float,
    env: dict[str, str] | None = None,
) -> tuple[int, str]:
    argv = [
        maestro_bin(),
        "test",
        str(flow),
        "--device",
        device_id,
        "--format",
        "junit",
        "--output",
        str(junit_path),
    ]
    if platform == "ios":
        argv.extend(["--platform", "ios"])
    result = run_command(argv, env=env, timeout=timeout)
    output = redact_secrets((result.stdout or "") + (result.stderr or ""))
    return result.exit_code, output


def capture_hierarchy(device_id: str, dest: Path) -> None:
    result = run_command([maestro_bin(), "hierarchy", "--device", device_id])
    text = redact_secrets(result.stdout or result.stderr or "")
    dest.write_text(text, encoding="utf-8")