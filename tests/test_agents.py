"""Provider and agent configuration tests — Fase 2 acceptance criteria."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from agent_builder.config import (
    GLOBAL_CONFIG_FILE,
    add_agent_fallback,
    load_global_config,
    load_repo_agents,
    pin_agent,
    resolve_agents,
    set_agent,
    set_agent_active_target,
    swap_agents,
    unpin_agent,
)
from agent_builder.providers.base import RunRequest
from agent_builder.providers.claude import ClaudeAdapter
from agent_builder.providers.catalog import load_catalog
from agent_builder.providers.events import (
    FileRead,
    StreamState,
    TextDelta,
    ToolCallStart,
    TurnEnd,
    UsageUpdate,
)
from agent_builder.providers.registry import get_adapter

ROOT = Path(__file__).resolve().parents[1]
CLI_BIN = ROOT / ".venv" / "bin" / "agent_builder"
STREAM_FIXTURE = ROOT / "tests" / "fixtures" / "providers" / "claude_stream.jsonl"


@pytest.fixture
def isolated_global_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    config_dir = tmp_path / "config" / "agent_builder"
    config_dir.mkdir(parents=True)
    config_file = config_dir / "config.yaml"
    monkeypatch.setattr("agent_builder.config.GLOBAL_CONFIG_DIR", config_dir)
    monkeypatch.setattr("agent_builder.config.GLOBAL_CONFIG_FILE", config_file)
    return config_file


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".git").mkdir()
    return repo


def test_claude_build_command_disallows_edits() -> None:
    adapter = ClaudeAdapter(load_catalog()["claude"])
    req = RunRequest(
        prompt="test",
        model="claude-sonnet-5",
        allow_edits=False,
        stream=True,
        workspace_dirs=[Path("/tmp")],
        session_id=None,
        resume=False,
        effort=None,
        allowed_tools=None,
        disallowed_tools=None,
        cwd=Path("/tmp"),
    )
    cmd = adapter.build_command(req)
    assert "--disallowed-tools" in cmd
    idx = cmd.index("--disallowed-tools")
    disallowed = cmd[idx + 1 : idx + 4]
    assert "Edit" in disallowed
    assert "Write" in disallowed
    assert "NotebookEdit" in disallowed
    assert "--permission-mode" in cmd
    assert cmd[cmd.index("--permission-mode") + 1] == "default"


def test_cursor_parse_stream_line_fixture() -> None:
    from pathlib import Path

    from agent_builder.providers.cursor import CursorAdapter
    from agent_builder.providers.events import (
        FileRead,
        StreamState,
        TextDelta,
        ToolCallStart,
        TurnEnd,
        UsageUpdate,
    )

    fixture = Path(__file__).parent / "fixtures" / "providers" / "cursor_stream.jsonl"
    adapter = CursorAdapter(load_catalog()["cursor"])
    state = StreamState()
    events = []
    for line in fixture.read_text(encoding="utf-8").splitlines():
        events.extend(adapter.parse_stream_line(line, state))

    assert any(isinstance(event, TextDelta) for event in events)
    assert any(isinstance(event, ToolCallStart) for event in events)
    assert any(isinstance(event, UsageUpdate) for event in events)
    assert any(isinstance(event, TurnEnd) for event in events)
    assert state.tool_calls == 1
    assert "catalog-route-v2" in state.final_text or ""


def test_claude_parse_stream_line_fixture() -> None:
    adapter = ClaudeAdapter(load_catalog()["claude"])
    state = StreamState()
    events = []
    for line in STREAM_FIXTURE.read_text(encoding="utf-8").splitlines():
        events.extend(adapter.parse_stream_line(line, state))

    assert any(isinstance(event, TextDelta) for event in events)
    assert any(isinstance(event, ToolCallStart) for event in events)
    assert any(isinstance(event, FileRead) for event in events)
    assert any(isinstance(event, UsageUpdate) for event in events)
    assert any(isinstance(event, TurnEnd) for event in events)
    assert state.session_id == "sess-abc-123"
    assert state.final_text == "Hello world"


def test_claude_parse_stream_line_garbage_returns_empty() -> None:
    adapter = ClaudeAdapter(load_catalog()["claude"])
    state = StreamState()
    assert adapter.parse_stream_line("not json at all", state) == []
    assert adapter.parse_stream_line("", state) == []


def test_agent_set_persists_global(isolated_global_config: Path) -> None:
    set_agent("planner", "claude", model="claude-opus-5", scope="global")
    config = load_global_config()
    assert config["agents"]["planner"]["provider"] == "claude"
    assert config["agents"]["planner"]["model"] == "claude-opus-5"

    resolved = resolve_agents()
    assert resolved["planner"].provider == "claude"
    assert resolved["planner"].model == "claude-opus-5"
    assert resolved["planner"].origin == "global"
    assert resolved["planner"].fallbacks == ()


def test_agent_set_repo_scope(git_repo: Path, isolated_global_config: Path) -> None:
    set_agent(
        "builder",
        "cursor",
        model="composer-2.5",
        scope="repo",
        repo_root=git_repo,
    )
    agents = load_repo_agents(git_repo)
    assert agents["builder"]["provider"] == "cursor"
    assert agents["builder"]["model"] == "composer-2.5"
    assert (git_repo / ".ai" / "local" / "agents.yaml").is_file()

    resolved = resolve_agents(git_repo)
    assert resolved["builder"].origin == "repo"
    assert resolved["builder"].provider == "cursor"


def test_repo_local_is_gitignored() -> None:
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert ".ai/local/" in gitignore


def test_agent_swap_exchanges_provider_model_effort(
    isolated_global_config: Path,
) -> None:
    set_agent("planner", "claude", model="claude-opus-5", effort="high", scope="global")
    set_agent("builder", "cursor", model="composer-2.5", effort="low", scope="global")
    swap_agents(scope="global")

    resolved = resolve_agents()
    assert resolved["planner"].provider == "cursor"
    assert resolved["planner"].model == "composer-2.5"
    assert resolved["planner"].effort == "low"
    assert resolved["builder"].provider == "claude"
    assert resolved["builder"].model == "claude-opus-5"
    assert resolved["builder"].effort == "high"


def test_agent_fallback_route_is_persisted_and_resolved(
    isolated_global_config: Path,
) -> None:
    set_agent("planner", "claude", model="claude-sonnet-5", scope="global")
    add_agent_fallback(
        "planner",
        "opencode",
        model="opencode-go/glm-5.3",
        scope="global",
    )

    config = load_global_config()
    assert config["schema_version"] == 2
    assert config["agents"]["planner"]["primary"]["provider"] == "claude"
    fallback = config["agents"]["planner"]["fallbacks"][0]
    assert fallback["model"] == "opencode-go/glm-5.3"
    assert fallback["billing_profile"] == "opencode-go"

    resolved = resolve_agents()
    assert resolved["planner"].provider == "claude"
    assert resolved["planner"].fallbacks[0].provider == "opencode"
    assert resolved["planner"].fallbacks[0].model == "opencode-go/glm-5.3"


def test_agent_active_target_and_pin_are_persisted(
    isolated_global_config: Path,
) -> None:
    set_agent("builder", "cursor", model="composer-2.5", scope="global")
    add_agent_fallback(
        "builder",
        "opencode",
        model="opencode-go/glm-5.3-flash",
        scope="global",
    )

    set_agent_active_target("builder", active_index=1, scope="global")
    pin_agent("builder", scope="global")
    resolved = resolve_agents()["builder"]

    assert resolved.active_index == 1
    assert resolved.manual_pin is True

    unpin_agent("builder", scope="global")
    assert resolve_agents()["builder"].manual_pin is False


def test_invalid_model_raises() -> None:
    with pytest.raises(ValueError, match="unknown model"):
        set_agent("planner", "claude", model="modelo-inventado", scope="global")


def test_unknown_provider_raises() -> None:
    with pytest.raises(ValueError, match="unknown provider"):
        set_agent("planner", "no-such-provider", scope="global")


def test_get_adapter_unknown_provider() -> None:
    with pytest.raises(KeyError, match="unknown provider"):
        get_adapter("missing-provider")


def test_agent_models_lists_catalog() -> None:
    result = subprocess.run(
        [str(CLI_BIN), "agent", "models", "claude"],
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    assert result.returncode == 0
    assert "claude-sonnet-5" in result.stdout
    assert "default" in result.stdout
    # Tier and best_for come from the catalog and must reach the user.
    assert "balanced" in result.stdout
    assert "best for: implementation, review" in result.stdout


def test_agent_models_json_lists_tier_and_best_for() -> None:
    result = subprocess.run(
        [str(CLI_BIN), "agent", "models", "claude", "--json"],
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["claude"]["default_model"] == "claude-sonnet-5"
    sonnet = next(
        m for m in payload["claude"]["models"] if m["id"] == "claude-sonnet-5"
    )
    assert sonnet["tier"] == "balanced"
    assert sonnet["best_for"] == ["implementation", "review"]


def test_agent_models_opencode_defaults_to_go_profile() -> None:
    result = subprocess.run(
        [str(CLI_BIN), "agent", "models", "opencode", "--json"],
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    ids = [model["id"] for model in payload["opencode"]["models"]]
    assert ids == [
        "opencode-go/glm-5.3",
        "opencode-go/glm-5.2",
        "opencode-go/glm-5.3-flash",
        "opencode-go/minimax-m3",
    ]
    assert all(
        model["billing_profile"] == "opencode-go"
        for model in payload["opencode"]["models"]
    )


def test_agent_models_opencode_all_keeps_non_go_catalog_entries() -> None:
    result = subprocess.run(
        [str(CLI_BIN), "agent", "models", "opencode", "--json", "--all"],
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    ids = [model["id"] for model in payload["opencode"]["models"]]
    assert "opencode/big-pickle" in ids
    assert "opencode-go/gpt-5.6-luna" in ids


def test_agent_models_rejects_unknown_provider() -> None:
    result = subprocess.run(
        [str(CLI_BIN), "agent", "models", "does-not-exist"],
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    assert result.returncode == 1
    assert "Available: claude, cursor, ollama, opencode" in result.stdout


def test_catalog_opencode_models_use_real_ids() -> None:
    """Ids resolved with the authenticated `opencode models` command."""
    entry = load_catalog()["opencode"]
    ids = [model.id for model in entry.models]
    assert "opencode/big-pickle" in ids
    assert "opencode/mimo-v2.5-free" in ids
    assert "opencode-go/gpt-5.6-luna" in ids
    assert "opencode/hy3-free" not in ids
    assert "opencode/x-preview-f-free" not in ids
    assert len(ids) == 34
    assert entry.default_model == "opencode-go/glm-5.3-flash"
    go_models = [model for model in entry.models if model.profile == "go"]
    assert [model.id for model in go_models] == [
        "opencode-go/glm-5.3",
        "opencode-go/glm-5.2",
        "opencode-go/glm-5.3-flash",
        "opencode-go/minimax-m3",
    ]
    assert {model.billing_profile for model in go_models} == {"opencode-go"}
    adapter = get_adapter("opencode")
    assert adapter.id == "opencode"
    assert adapter.executable == "opencode"
    assert adapter.capabilities.supports_effort
    assert adapter.capabilities.supports_sessions
    assert adapter.capabilities.supports_streaming
    assert not adapter.capabilities.supports_tool_restriction
    assert not adapter.capabilities.supports_mcp_config
    assert adapter.new_session_id() is None


def test_catalog_cursor_models_use_real_ids() -> None:
    """Cursor uses its own ids, not Anthropic API ids; `claude-sonnet-5` is not one."""
    ids = [model.id for model in load_catalog()["cursor"].models]
    assert "auto" in ids
    assert "composer-2.5" in ids
    assert "claude-sonnet-5" not in ids
    assert "gpt-5.5" not in ids


def test_every_catalog_default_is_one_of_its_own_models() -> None:
    for provider_id, entry in load_catalog().items():
        ids = [model.id for model in entry.models]
        assert entry.default_model in ids, f"{provider_id} default is not in its model list"


def test_model_in_catalog_detects_stale_configuration() -> None:
    from agent_builder.config import model_in_catalog

    assert model_in_catalog("cursor", "composer-2.5")
    assert not model_in_catalog("cursor", "claude-sonnet-5")
    assert not model_in_catalog("no-such-provider", "auto")


def test_cursor_parses_its_list_models_output() -> None:
    from agent_builder.providers.cursor import _parse_model_list

    stdout = (
        "Available models\n"
        "\n"
        "auto - Auto (default)\n"
        "composer-2.5 - Composer 2.5\n"
        "claude-opus-5-thinking-high - Opus 5 1M Thinking\n"
        "\n"
        "Tip: use --model <id> (or /model <id> in interactive mode) to switch.\n"
    )
    assert _parse_model_list(stdout) == [
        "auto",
        "composer-2.5",
        "claude-opus-5-thinking-high",
    ]
