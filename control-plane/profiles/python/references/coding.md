# Python coding standards

Source inspiration: [AI coding rules for Python (2026)](https://thepromptshelf.dev/blog/ai-coding-rules-python-2026/).

## Style

- Target Python 3.11 or newer unless the project pins an older floor.
- Prefer f-strings for formatting; in logging use deferred formatting (`logger.info("x %s", x)`).
- Use `pathlib.Path` instead of `os.path` for filesystem work.
- Never use mutable default arguments (`def fn(items=None): items = items or []`).
- Never use bare `except:`; catch specific exceptions.
- Do not use `print()` in library or service code; use the `logging` module.

## Typing

- Annotate every parameter and return type on public functions and methods.
- Prefer `X | None` over `Optional[X]` and built-in generics (`list[str]`, `dict[str, int]`).
- Use `TypedDict` for structured dict payloads and `Protocol` for structural interfaces.
- Add `from __future__ import annotations` only when the project already uses it or needs it for forward refs — do not add it repo-wide for style alone.

## Errors and logging

- Raise domain-specific exceptions; chain with `raise ... from exc` when wrapping.
- Log at the appropriate level with context; do not swallow errors silently.