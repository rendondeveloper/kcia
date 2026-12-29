"""Android emulator / iOS simulator lifecycle for Maestro runs."""

from __future__ import annotations

import atexit
import fcntl
import os
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Literal

from agent_builder.e2e.exec import run_command

PlatformId = Literal["android", "ios"]
_LOCK_PATH = Path(tempfile.gettempdir()) / "agent_builder_e2e.lock"
_BOOT_POLL_SECONDS = 2.0
_MAX_BOOT_WAIT = 600.0

_started_by_us: list[tuple[PlatformId, str]] = []


class E2eEnvironmentError(RuntimeError):
    """Device or toolchain missing — not a code failure."""


@dataclass
class DeviceSession:
    platform: PlatformId
    device_id: str
    started: bool


def _acquire_machine_lock() -> int:
    fd = os.open(_LOCK_PATH, os.O_CREAT | os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        os.close(fd)
        raise E2eEnvironmentError(
            "another agent_builder E2E run holds the machine lock; wait for it to finish"
        ) from exc
    return fd


def _shutdown_started() -> None:
    global _started_by_us
    for platform, device_id in reversed(_started_by_us):
        if platform == "android":
            run_command(["adb", "-s", device_id, "emu", "kill"])
        elif platform == "ios":
            run_command(["xcrun", "simctl", "shutdown", device_id])
    _started_by_us = []


atexit.register(_shutdown_started)


@contextmanager
def machine_lock() -> Iterator[None]:
    fd = _acquire_machine_lock()
    try:
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _android_booted(device_id: str) -> bool:
    props = run_command(
        ["adb", "-s", device_id, "shell", "getprop", "sys.boot_completed"]
    )
    return props.stdout.strip() == "1"


def _wait_android_boot(device_id: str) -> None:
    deadline = time.monotonic() + _MAX_BOOT_WAIT
    while time.monotonic() < deadline:
        if _android_booted(device_id):
            return
        time.sleep(_BOOT_POLL_SECONDS)
    raise E2eEnvironmentError(f"Android device {device_id} did not finish booting")


def _ios_booted(device_id: str) -> bool:
    state = run_command(["xcrun", "simctl", "list", "devices", device_id])
    return "Booted" in state.stdout


def _wait_ios_boot(device_id: str) -> None:
    deadline = time.monotonic() + _MAX_BOOT_WAIT
    while time.monotonic() < deadline:
        if _ios_booted(device_id):
            return
        time.sleep(_BOOT_POLL_SECONDS)
    raise E2eEnvironmentError(f"iOS simulator {device_id} did not finish booting")


def ensure_device(platform: PlatformId, device_id: str | None) -> DeviceSession:
    """Resolve or start `device_id`; wait until the device is usable."""
    global _started_by_us
    if platform == "android":
        if device_id:
            run_command(["adb", "start-server"])
            devices = run_command(["adb", "devices"])
            if device_id not in devices.stdout:
                raise E2eEnvironmentError(f"Android device {device_id} not in `adb devices`")
            _wait_android_boot(device_id)
            return DeviceSession(platform, device_id, started=False)
        listing = run_command(["adb", "devices"])
        for line in listing.stdout.splitlines()[1:]:
            parts = line.split()
            if len(parts) >= 2 and parts[1] == "device":
                dev = parts[0]
                _wait_android_boot(dev)
                return DeviceSession(platform, dev, started=False)
        raise E2eEnvironmentError(
            "no Android device available; start an emulator or set platforms.android.device"
        )

    if platform == "ios":
        if device_id:
            boot = run_command(["xcrun", "simctl", "boot", device_id])
            started = boot.exit_code == 0
            if started:
                _started_by_us.append(("ios", device_id))
            _wait_ios_boot(device_id)
            return DeviceSession(platform, device_id, started=started)
        booted = run_command(["xcrun", "simctl", "list", "devices", "Booted"])
        for line in booted.stdout.splitlines():
            if "(" in line and "Booted" in line:
                uid = line.split("(")[1].split(")")[0]
                return DeviceSession(platform, uid, started=False)
        raise E2eEnvironmentError(
            "no booted iOS simulator; boot one or set platforms.ios.device"
        )

    raise E2eEnvironmentError(f"unknown platform {platform!r}")


def install_artifact(platform: PlatformId, device_id: str, artifact: Path) -> None:
    if platform == "android":
        result = run_command(["adb", "-s", device_id, "install", "-r", str(artifact)])
        if result.exit_code != 0:
            raise RuntimeError(f"adb install failed: {result.stderr or result.stdout}")
        return
    if platform == "ios":
        result = run_command(["xcrun", "simctl", "install", device_id, str(artifact)])
        if result.exit_code != 0:
            raise RuntimeError(f"simctl install failed: {result.stderr or result.stdout}")
        return
    raise RuntimeError(f"unsupported platform {platform}")