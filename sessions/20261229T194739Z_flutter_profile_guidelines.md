# Improve the Flutter profiles with the Sport Monitor guidelines

## Findings
- Most architecture, structure, model, and barrel rules already exist in `_dart-core`, but are repeated across prose, tables, and rule flags.
- The implementation wave never receives `architecture.md`. `flutter_ai_rules.md` (tag `style`) reaches no wave; it is only bundled by `init`.
- Missing: reuse before creating, one home per business rule, injected clock, test first, 100% coverage of new lines, no TODO/ignore, design system first, keeping content visible while refreshing.
- `sport_monitor/ai-system/changes/kcia-guardrails/kcia-guardrails.patch` already compacts the core references, but targets the old `kcia` 1.3.0 and does not apply here. I would port its content by hand.
- `sessions/20261229T192513Z_wip.md` describes an older, larger version of that patch (+21% tokens). This plan would replace it.

## Changes
1. **Tests first:** add `tests/test_flutter_guidelines.py` for the new rules, the waves they reach, and identical shared mobile/web files. See it fail.
2. **`_dart-core` references:** compact `architecture.md`, `coding.md`, and `validation.md` from the patch, keeping the repair-loop section of `validation.md`. Add reuse, scope, single business rule, and injected clock. In `testing.md`, add test first, coverage, and limits (exact, one above, one below).
3. **`_dart-core/profile.yaml`:** drop flags that repeat the references; add `require_zero_analyzer_issues`, `forbid_todo_comments`, and `forbid_lint_suppressions`.
4. **Zero infos:** add `--fatal-infos` to every `dart analyze` command in `_dart-core` and `backend-dart`, including scoped `verify`. `flutter analyze` already fails on infos.
5. **Flutter UI:** add the same `references/ui.md` (tag `coding`) to `mobile-flutter` and `web-flutter`: design system, l10n, refresh, semantics, contrast, large text, small screens. No shared `_flutter-core`: it would push custom profiles that extend these past the 3-level limit.
6. **Contradictions:** align `flutter_ai_rules.md` and the feature, bugfix, and PR-review workflows with the new rules. Use `fvm` only when the repo pins a version.
7. **Waves:** add `architecture` to the implementation wave's `reference_tags` in `waves.yaml`, and set `max_rounds: 5` in its `repair_loop`. State the same limit in `validation.md` (replacing the patch's 3 rounds and "until they pass"), update the README, and test that the wave stops at 5.
8. **Budgets and release:** refresh the prompt baseline and token caps, aiming below today's 17,646 per task. Update the changelog; bump CLI and control-plane by one minor (new guidance, stricter lint) from whatever is current: uncommitted Python-profile work in the tree also changes both versions, the changelog, and `tests/test_profiles.py`, so it should be committed first.

## Validation
- Run `profile validate`, the full `pytest` suite, and `init` on copies of the mobile and web fixtures.

## Decisions (answered by the user)
1. **State management:** depends on the project: Cubit, Bloc, Provider, or any other. No default is imposed; rules are written for any state manager.
2. **Repair rounds:** limited to 5, enforced with `max_rounds: 5` in `waves.yaml`. `work` fails after 5 repairs without passing, for every profile that does not set its own `retry_limit`.
3. **`--fatal-infos` on Dart backends:** accepted.
4. **Older plan (`20261229T192513Z_wip.md`):** replaced by this one. Its Firestore, local-first, e2e, and `.ai/guidelines` links stay out of this change.

## Limits and start
- TODOs and coverage are instructions, not automatic checks: the analyzer hides TODOs unless each project enables them in `analysis_options.yaml`.
- On your go-ahead: branch `feat/flutter-profile-guidelines`. Commits carry no AI attribution; push only after your "ok".

## Implementation (2026-12-29)
- Branch `feat/flutter-profile-guidelines`; changes applied per plan above.
- **Version:** minor bump CLI and control-plane **2.1.0 → 2.2.0** (stricter Dart lint guidance, new Flutter `ui.md`, repair cap at five rounds; no breaking CLI API).
- **Validation:** `profile validate`, full `pytest` (555 passed; two pre-existing `test_ask.py` failures unrelated to this change), `init` on `flutter_mobile` and `flutter_web` fixtures.
- **Token budget:** total task input cap **15346** (down from 17646).
