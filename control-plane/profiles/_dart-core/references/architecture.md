# Architecture

Follow clean architecture: presentation → domain ← data. This layout is mandatory for new
and modified features. If the repository differs, move it to this layout; do not propose
another one or ask whether to follow it.

## Layers

| Layer | Does | Never |
|---|---|---|
| presentation | UI state; calls use cases or repository interfaces | data sources, HTTP, storage, business rules |
| domain | entities, use cases, business rules, repository interfaces | Flutter, infrastructure packages, data, presentation |
| data | implements repositories, calls data sources, maps models | business rules, widgets, leaking JSON or storage types |

## Structure

```
lib/features/<feature>/
├── <feature>.dart                   # exports only the 3 layer barrels
├── data/
│   ├── data.dart
│   ├── data_sources/interface/      # <feature>_remote_data_source.dart, _local_
│   ├── data_sources/                # <feature>_remote_data_source_impl.dart
│   ├── mappers/<feature>_mapper.dart
│   ├── models/<feature>_model.dart
│   └── repositories/<feature>_repository_impl.dart
├── domain/
│   ├── domain.dart
│   ├── entities/<entity>.dart
│   ├── repositories/<feature>_repository.dart
│   └── usecases/<verb>_<noun>.dart
└── presentation/
    ├── presentation.dart
    ├── cubit/ or bloc/              # state holder and its state
    ├── screens/<feature>_screen.dart
    ├── views/                       # when a screen grows
    └── widgets/
```

- Model to entity goes through an injected mapper class, not an extension or a factory on
  the entity. Repositories receive data sources and mappers by constructor.
- Code used by two or more features lives in `core/` or a shared package, and never
  imports a feature.
- Model lifecycle state as a sealed `freezed` union, not as several flags.

## Barrels and imports

- One barrel per layer, exporting all its public symbols, and one per feature. None in
  sub-folders.
- Always use absolute `package:` paths.

| Importing from | Target | `show` |
|---|---|---|
| Same layer | concrete file | optional |
| Another layer | that layer's barrel | required |
| Another feature or package | its public barrel | required |

## Reuse and scope

- Before adding a type, widget, service, validator, or test helper, search the repository
  for an existing one. Extend or reuse it; do not add a parallel copy for the same job.
- Stay within the approved plan scope. No drive-by refactors or unrelated cleanups.

## Business rules and time

- Each business rule has **one** authoritative home (domain use case, entity, or shared
  package). Consumers call that API; they do not reimplement the rule locally.
- Pure policies receive clock and time dependencies through parameters or injected
  abstractions. Do not call `DateTime.now()` (or equivalent) inside domain business logic.