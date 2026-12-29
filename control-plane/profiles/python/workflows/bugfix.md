# Workflow: bugfix

1. Reproduce the failure with a failing test when possible.
2. Fix the root cause; avoid unrelated refactors in the same change.
3. Add a regression test that would have caught the bug.
4. Run `verify` in the modified package.