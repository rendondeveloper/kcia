# Testing

## Structure

- Organize tests with the AAA pattern: Arrange, Act, Assert.
- One concept per test; names that describe the expected behavior.
- Use `mocktail` for test doubles; avoid fragile manual mocks.

## Test-first and coverage

- For new or changed behavior, write the test **before** the production code. The first
  run should fail for the expected reason (missing symbol or wrong assertion), not pass by
  accident.
- Cover **100% of new or changed lines** with tests before handoff.
- Reuse existing test helpers and fixtures. Extract a shared helper when two new tests
  duplicate setup.
- No real timers, sleeps, or wall-clock waits in unit tests: inject clock, `FakeAsync`,
  or controllable futures.

## Coverage and limits

- All new business logic requires unit tests.
- Changes to repositories or datasources require integration tests when applicable.
- Don't reduce existing coverage without justification in the plan.
- Counting/threshold logic (attempts remaining, limits, pagination edges) needs explicit
  cases at the exact limit, one below, and one above (for example 9, 10, and 11 when the
  cap is 10).

## Test data

- Factories or builders for repeated fixtures.
- Avoid network or disk dependencies in unit tests.