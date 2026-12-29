# Maestro E2E (mobile-flutter)

Maestro drives the **compiled** app through the accessibility tree. It is not a `pubspec` dependency.

## Selectors

- **Never** use Flutter `Key` as a Maestro selector — Maestro does not see keys.
- Prefer `Semantics(identifier: 'login_button', child: …)` and `tapOn: { id: "login_button" }` (Flutter 3.19+).
- Visible text works without code, but only when the assertion is about that text.
- Use `semanticLabel` on icons when needed; write labels for people, not as opaque ids.
- Avoid `point` coordinates unless nothing else targets the widget.

## Flow shape

```yaml
appId: ${APP_ID}
---
- launchApp
- tapOn:
    id: login_button
- assertVisible: Home
```

- `inputText` types into the focused field — tap the field first.
- Use `extendedWaitUntil` for a specific element; `waitForAnimationToEnd` only settles animations.
- Give repeated list items distinct identifiers; use `index` only as a last resort.
- Handle OS permission dialogs inside the flow when they appear.

## Debugging

On "element not found", read the saved hierarchy from the failed E2E run before changing selectors — never guess.

## Credentials

Use `${MAESTRO_*}` env vars (from `.maestro/.env` or the shell), not literals in committed YAML.