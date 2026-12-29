# Python testing

## Framework

- Use pytest with fixtures for setup and teardown.
- Prefer exact assertions; avoid loose `assert True` placeholders.
- Mock or fake at system boundaries (network, clock, database), not internal helpers.
- Do not call `time.sleep()` in tests; inject clocks or wait on events.

## Structure

- One behavior per test; names describe the expected outcome.
- Mirror `src/` under `tests/unit/` and `tests/integration/`.
- For async tests, use `@pytest.mark.asyncio` unless the project enables pytest-asyncio auto mode.

## Coverage

- New business logic requires tests before handoff.
- Exercise boundary values (empty, single item, max, off-by-one), not only happy paths.