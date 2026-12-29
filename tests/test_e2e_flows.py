"""Tests for Maestro flow discovery and subflow limits."""

from __future__ import annotations

from pathlib import Path

from agent_builder.e2e.flows import collect_subflow_dependents, is_subflow_path, list_runnable_flows


def test_is_subflow_by_name(tmp_path: Path) -> None:
    flow = tmp_path / "login_subflow.yaml"
    flow.write_text("appId: test\n---\n- launchApp\n", encoding="utf-8")
    assert is_subflow_path(flow)


def test_collect_subflow_dependents_respects_limit(tmp_path: Path) -> None:
    maestro = tmp_path / ".maestro"
    maestro.mkdir()
    sub = maestro / "common.yaml"
    sub.write_text("# subflow\nappId: x\n---\n- launchApp\n", encoding="utf-8")
    parents: list[Path] = []
    for i in range(8):
        parent = maestro / f"flow_{i}.yaml"
        parent.write_text(
            f"appId: x\n---\n- runFlow: common.yaml\n- assertVisible: Home\n",
            encoding="utf-8",
        )
        parents.append(parent)
    selected, skipped = collect_subflow_dependents(maestro, sub, limit=5, prefer=[])
    assert len(selected) == 5
    assert len(skipped) == 3


def test_list_runnable_excludes_subflows(tmp_path: Path) -> None:
    maestro = tmp_path / ".maestro"
    maestro.mkdir()
    (maestro / "main.yaml").write_text("appId: x\n---\n- launchApp\n", encoding="utf-8")
    (maestro / "helper_subflow.yaml").write_text("appId: x\n---\n- launchApp\n", encoding="utf-8")
    runnable = list_runnable_flows(maestro)
    assert len(runnable) == 1
    assert runnable[0].name == "main.yaml"