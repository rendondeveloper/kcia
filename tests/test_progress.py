"""Live wave progress reporting."""

from __future__ import annotations

import io
import time
from pathlib import Path

import pytest

from agent_builder.providers.events import FileRead, FileWrite, TextDelta, ToolCallStart, UsageUpdate
from agent_builder.waves.progress import MultiWaveProgress, StepProgress, WaveProgress


@pytest.fixture()
def git_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".git").mkdir()
    return repo


class _FakeTty(io.StringIO):
    def isatty(self) -> bool:
        return True


def _progress(stream: io.StringIO, *, enabled: bool | None = None) -> WaveProgress:
    return WaveProgress(
        "implementation",
        "builder",
        "cursor",
        "claude-sonnet-5",
        stream=stream,
        enabled=enabled,
    )


def _multi(
    stream: io.StringIO,
    *,
    enabled: bool | None = None,
    periodic_updates: bool = False,
    periodic_tick: float = 2.0,
    clock=None,
) -> MultiWaveProgress:
    kwargs: dict = {
        "stream": stream,
        "enabled": enabled,
        "periodic_updates": periodic_updates,
        "periodic_tick": periodic_tick,
    }
    if clock is not None:
        kwargs["clock"] = clock
    return MultiWaveProgress(
        "implementation",
        "builder",
        "cursor",
        "claude-sonnet-5",
        ["backend-dart", "mobile-flutter"],
        **kwargs,
    )


def test_non_tty_emits_plain_lines_without_escapes() -> None:
    buf = io.StringIO()
    progress = _progress(buf, enabled=False)
    progress.start()
    progress.handle(ToolCallStart(name="Read", input_preview="lib/main.dart"))
    progress.finish()

    output = buf.getvalue()
    assert "\r" not in output
    lines = output.strip().splitlines()
    assert lines[0] == "implementation · builder · cursor/claude-sonnet-5 — running"
    assert "completed" in lines[1]


def test_non_tty_periodic_emits_multiple_status_lines() -> None:
    buf = io.StringIO()
    progress = WaveProgress(
        "implementation",
        "builder",
        "cursor",
        "claude-sonnet-5",
        stream=buf,
        enabled=False,
        periodic_updates=True,
        periodic_tick=0.05,
    )
    progress.start()
    time.sleep(0.15)
    progress.handle(ToolCallStart(name="Read", input_preview="lib/main.dart"))
    time.sleep(0.05)
    progress.finish()

    output = buf.getvalue()
    assert "\r" not in output
    status_lines = [
        line
        for line in output.strip().splitlines()
        if line.startswith("⠋") or line.startswith("⠙") or line.startswith("⠹")
    ]
    assert len(status_lines) >= 2
    assert "running" not in output
    assert "completed" in output


def test_non_tty_periodic_reflects_activity_updates() -> None:
    clock = {"now": 0.0}
    buf = io.StringIO()
    progress = WaveProgress(
        "implementation",
        "builder",
        "cursor",
        "claude-sonnet-5",
        stream=buf,
        enabled=False,
        periodic_updates=True,
        periodic_tick=0.01,
        clock=lambda: clock["now"],
    )
    progress.start()
    progress.handle(FileWrite(path="/repo/lib/b.dart"))
    time.sleep(0.05)
    progress.finish()

    assert "writing lib/b.dart" in buf.getvalue()


def test_summary_names_wave_agent_and_model() -> None:
    buf = io.StringIO()
    progress = _progress(buf, enabled=False)
    progress.start()
    progress.handle(ToolCallStart(name="Read", input_preview="a.dart"))
    progress.handle(ToolCallStart(name="Edit", input_preview="b.dart"))
    progress.handle(FileWrite(path="/repo/lib/b.dart"))
    progress.handle(UsageUpdate(input_tokens=4000, output_tokens=9000, cached=0))
    progress.finish()

    summary = buf.getvalue().strip().splitlines()[-1]
    assert "implementation · builder · cursor/claude-sonnet-5" in summary
    assert "2 tool calls" in summary
    assert "1 file written" in summary
    assert "13k tokens" in summary


def test_failed_wave_is_reported_as_failed() -> None:
    buf = io.StringIO()
    progress = _progress(buf, enabled=False)
    progress.start()
    progress.finish(failed=True)
    assert "failed" in buf.getvalue()


def test_tty_render_stays_within_terminal_width() -> None:
    buf = _FakeTty()
    progress = _progress(buf)
    progress.handle(ToolCallStart(name="Read", input_preview="x" * 500))
    # Drive one frame directly rather than racing the animation thread.
    progress._animate_once()
    frame = buf.getvalue().lstrip("\r").rstrip()
    assert len(frame) < 200
    assert "\n" not in frame


def test_events_update_the_reported_activity() -> None:
    buf = io.StringIO()
    progress = _progress(buf, enabled=False)

    progress.handle(FileRead(path="/repo/lib/a.dart"))
    assert progress.activity == "reading lib/a.dart"

    progress.handle(FileWrite(path="/repo/lib/b.dart"))
    assert progress.activity == "writing lib/b.dart"

    progress.handle(TextDelta(text="hello"))
    assert progress.activity == "writing response"


def test_context_manager_finishes_the_line() -> None:
    buf = io.StringIO()
    with _progress(buf, enabled=False):
        pass
    assert "completed" in buf.getvalue()


def test_run_wave_forwards_provider_events_and_announces_the_agent(git_repo) -> None:
    """The whole point: events must reach the reporter through run_wave."""
    from agent_builder.providers.base import RunResult
    from agent_builder.waves.runner import run_wave
    from agent_builder.waves.session import Session

    Session.create(git_repo, text="fix bug", mode="prompt")
    session = Session.load(git_repo)

    def fake_runner(adapter, req, *, on_event=None):
        assert on_event is not None, "run_wave must forward on_event"
        on_event(ToolCallStart(name="Read", input_preview="lib/main.dart"))
        on_event(FileWrite(path="/repo/lib/main.dart"))
        return RunResult(output_text="# Understanding\n\ndone", exit_code=0)

    seen: list = []
    started: list = []
    result = run_wave(
        "understanding",
        session,
        provider_runner=fake_runner,
        on_event=seen.append,
        on_wave_start=lambda wave, agent: started.append((wave.id, agent.provider, agent.model)),
    )

    assert result.status == "completed"
    assert [type(event).__name__ for event in seen] == ["ToolCallStart", "FileWrite"]
    assert started and started[0][0] == "understanding"


def test_run_wave_still_accepts_runners_without_on_event(git_repo) -> None:
    """Older/simple runners take (adapter, req) only and must keep working."""
    from agent_builder.providers.base import RunResult
    from agent_builder.waves.runner import run_wave
    from agent_builder.waves.session import Session

    Session.create(git_repo, text="fix bug", mode="prompt")
    session = Session.load(git_repo)

    result = run_wave(
        "understanding",
        session,
        provider_runner=lambda *_a, **_k: RunResult(output_text="ok", exit_code=0),
        on_event=lambda event: None,
    )
    assert result.status == "completed"


def test_summary_leads_with_elapsed_time() -> None:
    clock = {"now": 0.0}
    buf = io.StringIO()
    progress = WaveProgress(
        "implementation",
        "builder",
        "cursor",
        "claude-sonnet-5",
        stream=buf,
        enabled=False,
        clock=lambda: clock["now"],
    )
    progress.start()
    clock["now"] = 612.0
    progress.finish()

    summary = buf.getvalue().strip().splitlines()[-1]
    assert "completed (10m12s," in summary


def test_elapsed_is_zero_before_the_wave_starts() -> None:
    progress = _progress(io.StringIO(), enabled=False)
    assert progress.elapsed == 0.0


def test_step_progress_off_tty_periodic_emits_status_lines() -> None:
    buf = io.StringIO()
    step = StepProgress(
        "Pushing `main`",
        stream=buf,
        enabled=False,
        periodic_updates=True,
        periodic_tick=0.05,
    )
    step.start()
    time.sleep(0.12)
    step.finish()

    output = buf.getvalue()
    assert "\r" not in output
    assert "Pushing `main`" in output
    assert any(line and line[0] in "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏" for line in output.splitlines())


def test_step_progress_off_tty_without_periodic_stays_silent() -> None:
    buf = io.StringIO()
    step = StepProgress(
        "Pushing `main`",
        stream=buf,
        enabled=False,
        periodic_updates=False,
    )
    step.start()
    step.finish()
    assert buf.getvalue() == ""


def test_fetch_with_progress_enables_periodic_updates(monkeypatch, tmp_path: Path) -> None:
    from agent_builder.commands.work import _fetch_with_progress
    from agent_builder.integrations.tickets import FetchResult

    captured: dict = {}

    class FakeProgress:
        def __init__(self, *args, **kwargs):
            captured.update(kwargs)

        def start(self) -> None:
            return None

        def finish(self, *, failed: bool = False) -> None:
            return None

        def note(self, text: str) -> None:
            return None

        def handle(self, event: object) -> None:
            return None

    monkeypatch.setattr("agent_builder.commands.work.WaveProgress", FakeProgress)
    monkeypatch.setattr(
        "agent_builder.commands.work.fetch_agent",
        lambda repo: type("Agent", (), {"provider": "cursor", "model": "x"})(),
    )
    monkeypatch.setattr(
        "agent_builder.commands.work.fetch_ticket",
        lambda *args, **kwargs: FetchResult(path=tmp_path / "ticket.md"),
    )
    _fetch_with_progress(tmp_path, "ABC-1")
    assert captured.get("periodic_updates") is True


def test_multi_events_stay_on_their_own_profile() -> None:
    progress = _multi(io.StringIO(), enabled=False)
    progress.handle(FileRead(path="/repo/lib/a.dart"), profile_id="backend-dart")
    progress.handle(FileWrite(path="/repo/lib/b.dart"), profile_id="mobile-flutter")
    assert progress.activity_for("backend-dart") == "reading lib/a.dart"
    assert progress.activity_for("mobile-flutter") == "writing lib/b.dart"


def test_multi_handle_routes_by_event_profile_id() -> None:
    progress = _multi(io.StringIO(), enabled=False)
    event = FileWrite(path="/repo/lib/a.dart")
    event.profile_id = "backend-dart"
    progress.handle(event)
    assert progress.activity_for("backend-dart") == "writing lib/a.dart"
    assert progress.activity_for("mobile-flutter") == "waiting"


def test_multi_unknown_profile_is_ignored() -> None:
    progress = _multi(io.StringIO(), enabled=False)
    progress.handle(FileWrite(path="/repo/lib/a.dart"), profile_id="web-flutter")
    assert progress.activity_for("backend-dart") == "waiting"
    assert progress.activity_for("mobile-flutter") == "waiting"


def test_multi_note_updates_every_profile() -> None:
    progress = _multi(io.StringIO(), enabled=False)
    progress.note("stopping…")
    assert progress.activity_for("backend-dart") == "stopping…"
    assert progress.activity_for("mobile-flutter") == "stopping…"


def test_multi_non_tty_emits_running_then_per_profile_summaries() -> None:
    buf = io.StringIO()
    progress = _multi(buf, enabled=False)
    progress.start()
    progress.handle(ToolCallStart(name="Read", input_preview="a.dart"), profile_id="backend-dart")
    progress.handle(FileWrite(path="/repo/lib/b.dart"), profile_id="mobile-flutter")
    progress.finish()

    output = buf.getvalue()
    assert "\r" not in output
    lines = output.strip().splitlines()
    assert lines[0] == "implementation · builder · cursor/claude-sonnet-5 — running"
    assert output.count("completed") == 2
    assert "backend-dart" in output
    assert "mobile-flutter" in output
    assert "1 tool call" in output
    assert "1 file written" in output


def test_multi_non_tty_periodic_emits_one_line_per_profile() -> None:
    buf = io.StringIO()
    progress = _multi(buf, enabled=False, periodic_updates=True, periodic_tick=0.05)
    progress.start()
    progress.handle(FileWrite(path="/repo/lib/a.dart"), profile_id="backend-dart")
    progress.handle(FileRead(path="/repo/lib/b.dart"), profile_id="mobile-flutter")
    time.sleep(0.15)
    progress.finish()

    output = buf.getvalue()
    assert "\r" not in output
    assert "running" not in output
    status_lines = [
        line
        for line in output.strip().splitlines()
        if line[:1] in "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
    ]
    assert len(status_lines) >= 4
    assert any("backend-dart" in line and "writing lib/a.dart" in line for line in status_lines)
    assert any("mobile-flutter" in line and "reading lib/b.dart" in line for line in status_lines)
    assert output.count("completed") == 2


def test_multi_finish_emits_per_profile_summary() -> None:
    clock = {"now": 0.0}
    buf = io.StringIO()
    progress = _multi(buf, enabled=False, clock=lambda: clock["now"])
    progress.start()
    clock["now"] = 612.0
    progress.finish()

    output = buf.getvalue()
    summaries = [line for line in output.strip().splitlines() if "completed" in line]
    assert len(summaries) == 2
    assert all("10m12s" in line for line in summaries)
    assert any("backend-dart" in line for line in summaries)
    assert any("mobile-flutter" in line for line in summaries)


def test_multi_failed_wave_is_reported_as_failed() -> None:
    buf = io.StringIO()
    progress = _multi(buf, enabled=False)
    progress.start()
    progress.finish(failed=True)
    assert "failed" in buf.getvalue()
    assert "completed" not in buf.getvalue()


def test_multi_tty_redraws_each_profile_line() -> None:
    buf = _FakeTty()
    progress = _multi(buf, enabled=True)
    progress.handle(FileWrite(path="/repo/lib/a.dart"), profile_id="backend-dart")
    progress.handle(FileRead(path="/repo/lib/b.dart"), profile_id="mobile-flutter")
    progress._animate_once()
    first = buf.getvalue()
    assert "implementation · builder · cursor/claude-sonnet-5" in first
    assert "backend-dart" in first
    assert "mobile-flutter" in first
    assert "writing lib/a.dart" in first
    assert "reading lib/b.dart" in first
    assert first.count("\n") >= 2

    progress._animate_once()
    assert "\033[" in buf.getvalue()


def test_multi_tty_render_stays_within_terminal_width() -> None:
    buf = _FakeTty()
    progress = _multi(buf, enabled=True)
    progress.handle(
        ToolCallStart(name="Read", input_preview="x" * 500),
        profile_id="backend-dart",
    )
    progress._animate_once()
    for raw in buf.getvalue().splitlines():
        line = raw.lstrip("\r")
        assert len(line) < 200
