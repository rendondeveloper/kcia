# Dart coding standards

- Types in `PascalCase`, members in `camelCase`, files in `snake_case.dart`. Descriptive
  names with role suffixes: `*Repository`, `*DataSource`, `*UseCase`, `*Cubit`.
- Order imports: SDK, external packages, internal packages.
- Short functions with one responsibility. Avoid deep nesting. Always use braces.
- No `print` in production; use structured logging.
- Use `freezed` for immutable models, not `Equatable`, and `json_serializable` for JSON.
  Never edit generated files.
- Every state field read in a build callback must trigger its rebuild: `buildWhen` or
  `listenWhen` (Bloc), `Selector` (Provider), `ref.watch` with `select` (Riverpod).