"""Fetching a Jira issue into the task context."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from agent_builder.config import save_repo_agents
from agent_builder.integrations.tickets import atlassian_available, fetch_ticket
from agent_builder.mcp.config import save_enabled
from agent_builder.providers.base import (
    ProviderCapabilities,
    ProviderFailure,
    ProviderFailureKind,
    RunResult,
)
from agent_builder.waves.session import Session, context_dir

ROOT = Path(__file__).resolve().parents[1]
CLI_BIN = ROOT / ".venv" / "bin" / "agent_builder"

TICKET = """# PROJ-123 — Loader on launch

## Description
Show a progress indicator while the app starts.
"""


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    target = tmp_path / "melos_mono"
    shutil.copytree(ROOT / "tests" / "fixtures" / "repos" / "melos_mono", target)
    subprocess.run(["git", "init", "-q", str(target)], check=True)
    subprocess.run(
        [str(CLI_BIN), "init", "--yes", "--path", str(target)], check=True, capture_output=True
    )
    return target


def _runner(text: str, seen: dict | None = None):
    def run(_adapter, req, **_kwargs):
        if seen is not None:
            seen["prompt"] = req.prompt
            seen["mcp_config"] = req.mcp_config
            seen["allow_edits"] = req.allow_edits
            seen["mcp_tools"] = req.mcp_tools
        return RunResult(output_text=text, exit_code=0)

    return run


def _fake_adapter(provider: str):
    return SimpleNamespace(
        id=provider,
        display_name=provider,
        executable=provider,
        capabilities=ProviderCapabilities(
            supports_streaming=True,
            supports_sessions=True,
            supports_effort=True,
            supports_tool_restriction=False,
            supports_mcp_config=True,
        ),
        locate=lambda: f"/usr/bin/{provider}",
    )


def test_requires_the_atlassian_server(repo: Path) -> None:
    assert not atlassian_available(repo)
    result = fetch_ticket(repo, "PROJ-123", provider_runner=_runner(TICKET))
    assert not result.ok
    assert "agent_builder mcp add atlassian" in (result.error or "")


def test_writes_the_issue_into_the_task_context(repo: Path) -> None:
    save_enabled(repo, {"atlassian": {}})
    result = fetch_ticket(repo, "PROJ-123", provider_runner=_runner(TICKET))

    assert result.ok
    assert result.path == context_dir(repo) / "ticket.md"
    assert "Show a progress indicator" in result.path.read_text(encoding="utf-8")


def test_fetch_ticket_falls_back_on_confirmed_quota_failure(repo: Path) -> None:
    save_enabled(repo, {"atlassian": {}})
    save_repo_agents(
        repo,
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
    captured_models: list[str] = []

    def runner(adapter, req, **_kwargs):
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
        return RunResult(output_text=TICKET, exit_code=0)

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr("agent_builder.integrations.tickets.get_adapter", _fake_adapter)
        monkeypatch.setattr("agent_builder.execution.coordinator.get_adapter", _fake_adapter)
        result = fetch_ticket(repo, "PROJ-123", provider_runner=runner)

    assert result.ok
    assert captured_models == ["composer-2.5", "opencode-go/glm-5.3"]


def test_the_fetch_is_read_only_and_carries_the_mcp_config(repo: Path) -> None:
    """It must not be able to edit the repository, and it needs the server."""
    save_enabled(repo, {"atlassian": {}})
    seen: dict = {}
    fetch_ticket(repo, "PROJ-123", provider_runner=_runner(TICKET, seen))

    assert seen["allow_edits"] is False
    assert seen["mcp_config"] is not None
    assert "PROJ-123" in seen["prompt"]


def test_a_blocked_response_is_reported_not_written(repo: Path) -> None:
    """`BLOCKED: no access` must not become the ticket body."""
    save_enabled(repo, {"atlassian": {}})
    result = fetch_ticket(
        repo, "PROJ-123", provider_runner=_runner("BLOCKED: issue not found")
    )

    assert not result.ok
    assert result.error == "issue not found"
    assert not (context_dir(repo) / "ticket.md").exists()


def test_an_empty_response_is_reported_not_written(repo: Path) -> None:
    save_enabled(repo, {"atlassian": {}})
    result = fetch_ticket(repo, "PROJ-123", provider_runner=_runner("   "))
    assert not result.ok
    assert not (context_dir(repo) / "ticket.md").exists()


def test_a_provider_crash_is_reported_not_raised(repo: Path) -> None:
    """A failed fetch must not lose the task that was just created."""
    save_enabled(repo, {"atlassian": {}})

    def boom(*_args, **_kwargs):
        raise RuntimeError("network down")

    result = fetch_ticket(repo, "PROJ-123", provider_runner=boom)
    assert not result.ok
    assert "network down" in (result.error or "")


def test_the_fetched_body_reaches_the_wave_prompt(repo: Path) -> None:
    """The whole point: ticket mode used to send only the key."""
    from agent_builder.waves.definitions import get_wave
    from agent_builder.waves.prompts import build_prompt

    save_enabled(repo, {"atlassian": {}})
    Session.create(repo, text="PROJ-123", mode="ticket", ticket_key="PROJ-123")
    fetch_ticket(repo, "PROJ-123", provider_runner=_runner(TICKET))

    prompt = build_prompt(get_wave("understanding"), Session.load(repo))
    assert "Ticket: `PROJ-123`" in prompt
    assert "Show a progress indicator" in prompt


def test_prompt_mode_never_reads_a_stale_ticket(repo: Path) -> None:
    """ticket.md is only injected in ticket mode, so a leftover file is inert."""
    from agent_builder.waves.definitions import get_wave
    from agent_builder.waves.prompts import build_prompt

    context_dir(repo).mkdir(parents=True, exist_ok=True)
    (context_dir(repo) / "ticket.md").write_text(TICKET, encoding="utf-8")
    Session.create(repo, text="fix the overflow", mode="prompt")

    prompt = build_prompt(get_wave("understanding"), Session.load(repo))
    assert "Show a progress indicator" not in prompt


def test_enabling_the_mcp_is_enough_to_classify_a_ticket(repo: Path) -> None:
    """Requiring a manifest edit too meant `task init IP-116` silently became a
    prompt whose text happened to be an issue key."""
    from agent_builder.waves.session import classify_input, load_manifest_raw

    manifest = load_manifest_raw(repo)
    assert manifest["integrations"]["jira"]["enabled"] is False

    assert classify_input("IP-116", manifest) == "prompt"
    assert classify_input("IP-116", manifest, issue_tracker_connected=True) == "ticket"
    # Free-form text is still a prompt, and --prompt still wins.
    assert classify_input("fix the overflow", manifest, issue_tracker_connected=True) == "prompt"
    assert classify_input("IP-116", manifest, issue_tracker_connected=True, prompt=True) == "prompt"


def test_the_fetch_requests_the_read_only_tools(repo: Path) -> None:
    save_enabled(repo, {"atlassian": {}})
    seen: dict = {}
    fetch_ticket(repo, "PROJ-123", provider_runner=_runner(TICKET, seen))
    assert seen["mcp_tools"], "the fetch would be denied without an allowlist"
    assert all(t.startswith("mcp__atlassian__") for t in seen["mcp_tools"])


def test_the_fetch_streams_progress_events(repo: Path) -> None:
    """The fetch reports like a wave, instead of a static line for 12 seconds."""
    from agent_builder.providers.events import ToolCallStart

    save_enabled(repo, {"atlassian": {}})
    seen: list = []

    def streaming_runner(_adapter, req, *, on_event=None):
        assert on_event is not None, "fetch_ticket must forward on_event"
        on_event(ToolCallStart(name="mcp__atlassian__getJiraIssue", input_preview="PROJ-123"))
        return RunResult(output_text=TICKET, exit_code=0)

    result = fetch_ticket(
        repo, "PROJ-123", provider_runner=streaming_runner, on_event=seen.append
    )
    assert result.ok
    assert [type(e).__name__ for e in seen] == ["ToolCallStart"]


def test_runners_without_on_event_still_work(repo: Path) -> None:
    """Simple injected runners take (adapter, req) only."""
    save_enabled(repo, {"atlassian": {}})
    result = fetch_ticket(
        repo, "PROJ-123", provider_runner=_runner(TICKET), on_event=lambda _e: None
    )
    assert result.ok
