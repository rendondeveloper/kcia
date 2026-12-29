# Workflow: feature

1. Understand the scope and acceptance criteria.
2. Design the affected layers (domain, data, presentation).
3. Add or update failing tests for new behavior, then implement domain, data, and UI.
4. Run `verify` in the modified package (`dart test` / `flutter test` and analyze; use
   `fvm` only when the repository pins a Flutter SDK version).
