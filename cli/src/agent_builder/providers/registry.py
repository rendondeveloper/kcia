"""Provider adapter registry."""

from __future__ import annotations

import shutil
from importlib.metadata import entry_points
from typing import Any

from agent_builder.providers.base import ProviderAdapter
from agent_builder.providers.catalog import ProviderCatalogEntry, load_catalog
from agent_builder.providers.claude import ClaudeAdapter
from agent_builder.providers.cursor import CursorAdapter
from agent_builder.providers.ollama.adapter import OllamaAdapter
from agent_builder.providers.opencode import OpenCodeAdapter

AGENT_ROLES = ("planner", "builder")

_BUILTIN_ADAPTERS: dict[str, type] = {
    "claude": ClaudeAdapter,
    "cursor": CursorAdapter,
    "opencode": OpenCodeAdapter,
    "ollama": OllamaAdapter,
}


def get_adapter(provider_id: str) -> ProviderAdapter:
    registry = build_registry()
    if provider_id not in registry:
        available = ", ".join(sorted(registry))
        raise KeyError(f"unknown provider '{provider_id}'; available: {available}")
    return registry[provider_id]


def build_registry() -> dict[str, ProviderAdapter]:
    catalog = load_catalog()
    adapters: dict[str, ProviderAdapter] = {}

    for provider_id, adapter_cls in _BUILTIN_ADAPTERS.items():
        if provider_id in catalog:
            adapters[provider_id] = adapter_cls(catalog[provider_id])

    for entry_point in _provider_entry_points():
        adapter = entry_point.load()
        if hasattr(adapter, "id"):
            adapters[adapter.id] = adapter
        elif callable(adapter):
            instance = adapter()
            adapters[instance.id] = instance

    return adapters


def is_provider_installed(provider_id: str) -> bool:
    catalog = load_catalog()
    if provider_id not in catalog:
        return False
    registry = build_registry()
    adapter = registry.get(provider_id)
    if adapter is not None:
        return adapter.locate() is not None
    executable = catalog[provider_id].executable
    return shutil.which(executable) is not None


def _provider_entry_points() -> list[Any]:
    try:
        eps = entry_points(group="agent_builder.providers")
    except TypeError:
        eps = entry_points().get("agent_builder.providers", [])
    return list(eps)
