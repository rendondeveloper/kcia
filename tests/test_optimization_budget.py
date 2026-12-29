"""End-to-end optimization budget verification."""

from __future__ import annotations

from agent_builder.waves.definitions import load_waves
from agent_builder.waves.prompts import build_prompt_with_stats

PHASE0_TASK_TOKENS = 14834


def test_total_task_input_is_below_target(melos_session) -> None:
    """Sum of the 5 prompts for one task. Baseline commit 110af3b: ~14818 tokens."""
    total = sum(
        build_prompt_with_stats(wave, melos_session)[1].total_tokens
        for wave in load_waves()
    )
    # 12700 -> 12710: project.md moved from `TODO` to facts derived from the repository.
    # 12710 -> 12935: `BLOCKED:` protocol on all 5 waves. That context buys
    # correctness —stop instead of reasoning over a gap— not guidance noise.
    # 12935 -> 13120: analysis wave documents `depends_on` and integration checklist.
    # 13120 -> 13420: analysis wave gained the plan-metadata YAML block (title/type/
    # ticket/summary/affected_files/acceptance_criteria) that branch/commit/session
    # metadata now derives from instead of the raw prompt; documentation-final gained
    # the matching deviation-check instruction.
    # 13420 -> 15035: _dart-core guardrails (layer responsibilities, state-manager
    # consumption, boundary-value testing) surfaced in profile references.
    # 15035 -> 16719: canonical feature layout, barrel topology, and mapper
    # snippets added to architecture.md (analysis wave) plus a short coding
    # cross-ref.
    # 16719 -> 16773: validation.md requires zero analyzer warnings (analysis +
    # implementation waves).
    # 16773 -> 17178: wave-aware blocked protocol on post-understanding waves and
    # a directive implementation instruction.
    # 17178 -> 17298: mandatory feature layout policy in architecture.md and
    # source-trust guardrail.
    # 17298 -> 17337: analysis wave states the execution-roots contract (roots
    # may narrow manifest roots, never widen) so the block validates up front.
    # 17337 -> 17604: implementation repair section and validation.md scoped-test
    # guidance for the repair loop.
    # 17604 -> 17646: product rename `kcia` → `agent_builder` in control-plane copy.
    # 17646 -> 15346: compact Dart references, shared `ui.md`, fewer duplicated rule flags;
    # implementation gained architecture but overall task prompts shrank.
    # 15346 -> 15433: analysis wave e2e metadata block; mobile profiles may load maestro.md.
    assert total <= 15433
    assert total <= PHASE0_TASK_TOKENS * 1.05

