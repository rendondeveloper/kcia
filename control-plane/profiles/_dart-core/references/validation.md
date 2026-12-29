# Validation: zero warnings

## During `agent_builder work` (implementation wave)

- **Lint** runs package-wide (`dart analyze --fatal-infos` / `flutter analyze` as configured).
- **Test** runs only on test files this task changed or that the approved plan lists under
  `affected_files.tests` (scoped `dart test {test_files}` / `flutter test {test_files}`).
- **Verify** is scoped tests plus package-wide lint.
- If validation fails, the builder repairs and checks run again until they pass, you stop
  the run, or the wave hits **`max_rounds: 5`** on the implementation repair loop (unless
  the profile sets `validation.retry_limit`).

## Zero analyzer bar

- Every touched package ends with `No issues found!`: no errors, warnings, infos, or
  deprecated APIs. Issues that existed before count too.
- No `TODO`, `FIXME`, or `HACK` comments in code. Finish the work or report it as pending.
  Placeholder markers are only for plans and reports.
- Fix the cause. Never add `// ignore` or `// ignore_for_file`, lower a lint rule, edit
  generated files, delete or skip tests, or relax assertions.
- After **five** repair rounds without reaching zero, stop and report file, line, rule, and
  what was tried. The task is not done.

## Before handoff

- Run `verify` in each touched package, plus DCM if available.
- No secrets in code or fixtures. Visible text goes through i18n.