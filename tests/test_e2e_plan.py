"""Tests for Maestro plan metadata contract."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ".git").mkdir()
    return repo

from agent_builder.e2e.plan import PlanE2eError, parse_plan_e2e, validate_plan_e2e_for_profiles


def _plan_with_e2e(e2e_yaml: str) -> str:
    return f"""```yaml
type: feat
title: Add login screen
summary: User can sign in.
affected_files:
  modify: []
  create: []
  delete: []
  tests: []
acceptance_criteria:
  - Login works
e2e:
{e2e_yaml}
```

## Description

Work.
"""


def test_parse_plan_e2e_cases() -> None:
    text = _plan_with_e2e(
        """  cases:
    - id: login
      flow: flows/login.yaml
      initial_state: logged out
      test_data: MAESTRO_USER
      expected_result: Home visible
"""
    )
    parsed = parse_plan_e2e(text)
    assert parsed is not None
    assert parsed.none_reason is None
    assert len(parsed.cases) == 1
    assert parsed.cases[0].flow == "flows/login.yaml"


def test_parse_plan_e2e_none() -> None:
    text = _plan_with_e2e("  none:\n    reason: Internal refactor only\n")
    parsed = parse_plan_e2e(text)
    assert parsed is not None
    assert parsed.none_reason == "Internal refactor only"
    assert not parsed.cases


def test_validate_requires_e2e_for_mobile_flutter(git_repo: Path) -> None:
    (git_repo / ".ai" / "context").mkdir(parents=True, exist_ok=True)
    (git_repo / ".ai" / "context" / "plan.md").write_text(
        """```yaml
type: feat
title: Button color
summary: Tweak UI.
affected_files:
  modify: ["lib/main.dart"]
  create: []
  delete: []
  tests: []
acceptance_criteria:
  - Button is blue
```
""",
        encoding="utf-8",
    )
    with pytest.raises(PlanE2eError, match="e2e"):
        validate_plan_e2e_for_profiles(
            (git_repo / ".ai" / "context" / "plan.md").read_text(encoding="utf-8"),
            git_repo,
            ["mobile-flutter"],
        )


def test_validate_skips_when_e2e_none(git_repo: Path) -> None:
    text = _plan_with_e2e("  none:\n    reason: Docs only\n")
    validate_plan_e2e_for_profiles(text, git_repo, ["mobile-flutter"])