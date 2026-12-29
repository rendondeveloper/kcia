# Python architecture and layout

## Package layout

- Prefer `src/<package>/` with tests outside the importable tree.
- Split `tests/unit/` and `tests/integration/`; mirror the source tree under each.
- Use absolute imports from the installed package name (`from myapp.service import ...`).

## Layers

- Keep domain logic independent of frameworks and I/O.
- Isolate HTTP, databases, and filesystem access behind narrow interfaces.
- Do not import upper layers from lower layers (domain must not depend on API handlers).

## Imports

- Order: standard library, third party, first party, local.
- Use the formatter/linter the project configures for import sorting (often Ruff).