# Validation

## During `agent_builder work` (implementation wave)

- **Lint** runs package-wide (`dart analyze` / `flutter analyze` as configured).
- **Test** runs only on test files this task changed or that the approved plan lists under
  `affected_files.tests` (scoped `dart test {test_files}` / `flutter test {test_files}`).
- **Verify** is scoped tests plus package-wide lint.
- If validation fails, the builder repairs and checks run again until they pass or you
  stop the run. Do not delete, skip, or weaken tests to make them pass — fix the code.

## Before handoff

- Run `verify` (test + lint) at the root of the affected package as a final gate.
- Fix every analyzer finding — errors and warnings alike — before marking the task
  complete. A task is not done while `analyze` output is non-empty.
- If DCM is available in the project, run it on modified files.

## Quality

- No secrets or credentials in code or fixtures.
- User-visible text must go through i18n (`AppLocalizations` or equivalent).
