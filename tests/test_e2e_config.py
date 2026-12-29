"""Tests for `.ai/e2e.yaml` parsing."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".git").mkdir()
    return repo

from agent_builder.e2e.config import E2eConfigError, load_e2e_config, write_e2e_init


def test_write_e2e_init_idempotent(git_repo: Path) -> None:
    first = write_e2e_init(git_repo)
    second = write_e2e_init(git_repo)
    assert first == second
    config = load_e2e_config(git_repo)
    assert config is not None
    assert config.apps[0].platforms["android"].environment_name == "staging"


def test_rejects_production_environment(git_repo: Path) -> None:
    write_e2e_init(git_repo)
    path = git_repo / ".ai" / "e2e.yaml"
    text = path.read_text(encoding="utf-8").replace("staging", "production")
    path.write_text(text, encoding="utf-8")
    with pytest.raises(E2eConfigError):
        load_e2e_config(git_repo)