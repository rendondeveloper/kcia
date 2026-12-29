# Python data modeling

## In-memory models

- Use `@dataclass` for plain data containers without validation rules.
- Use `TypedDict` when the shape is a dict consumed at API boundaries.

## Validation at boundaries

- Use Pydantic v2 models for request/response and config parsing at edges.
- Call `model_dump()`, not the Pydantic v1 `.dict()` API.
- Settings belong in `pydantic-settings` (`BaseSettings` moved out of core Pydantic).