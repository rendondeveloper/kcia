# Workflow: refactor

1. Ensure existing tests pass before structural changes.
2. Refactor in small steps; keep behavior identical unless the plan says otherwise.
3. Update tests only when interfaces change.
4. Run `verify` after each meaningful step.