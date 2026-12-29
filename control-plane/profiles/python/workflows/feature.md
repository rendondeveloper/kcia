# Workflow: feature

1. Confirm scope and acceptance criteria.
2. Sketch modules and public APIs before implementation.
3. Implement domain logic first, then adapters (CLI, HTTP, jobs).
4. Add or extend unit tests under `tests/unit/`; integration tests when I/O changes.
5. Run `verify` (and `lint` / `typecheck` when configured) in the project root.