# Python validation gate

## Before handoff

- Run the profile `verify` command (and `lint` / `typecheck` when configured) in the affected project root.
- Fix failures in changed code; do not disable checks repo-wide to green a single change.

## Annotations

- Do not add blanket `# noqa` or `# type: ignore` without a short justification on the same line.
- Prefer fixing the underlying issue over suppressing the linter or type checker.