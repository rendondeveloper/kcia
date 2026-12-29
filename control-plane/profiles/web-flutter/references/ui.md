# Flutter UI

## Design system first

Before building a screen, sheet, dialog, or major section, search the repository for
existing widgets that match each needed piece (buttons, fields, cards, lists, chips, empty
states, loading indicators). Reuse them as-is. Extend shared widgets with optional
parameters only when defaults keep current call sites unchanged. Do not copy, wrap, or
fork widgets solely to restyle them. Shared UI belongs in `core/`, the design-system
package, or another shared module—not buried inside one feature.

## Theming and layout

- Use the project's centralized `ThemeData`, tokens, and spacing scale. Avoid hard-coded
  colors and text styles when the theme already exposes them.
- Support narrow widths and large system text: verify layouts at increased text scale and
  on small phone breakpoints.
- Meet contrast targets (4.5:1 for body text, 3:1 for large text). Pair with
  `references/accessibility.md` for semantics and screen-reader labels.

## l10n

- All user-visible strings go through the project's localization mechanism
  (`AppLocalizations`, ARB files, or equivalent). No literal user-facing strings in widgets.

## Refresh and loading

- Pull-to-refresh and background reloads keep existing content visible while new data
  loads. Prefer inline progress, skeletons, or subtle overlays; do not blank the whole
  screen unless the plan requires a full replace.