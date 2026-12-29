# Python environment and dependencies

## Dependencies

- Declare runtime and dev dependencies in `pyproject.toml`.
- Keep a local virtual environment in `.venv/`; do not commit it.
- Commit the lock file your toolchain produces (`uv.lock`, `poetry.lock`, or equivalent).

## Version pins

- Avoid exact pins in `pyproject.toml`; let the lock file pin versions for reproducibility.
- Use `uv sync`, `poetry install`, or `pip install -e .` according to what the repository documents.

## Commands

- Prefer `.venv/bin/python` when `.venv/` exists; otherwise `python` on PATH.
- When `uv.lock` or `poetry.lock` is present, run tools through `uv run` or `poetry run`.