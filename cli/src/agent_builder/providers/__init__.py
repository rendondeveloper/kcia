"""Provider adapters."""

from agent_builder.providers.base import (
    AuthStatus,
    ProviderAdapter,
    ProviderCapabilities,
    RunRequest,
    RunResult,
)
from agent_builder.providers.catalog import ProviderCatalogEntry, load_catalog
from agent_builder.providers.claude import ClaudeAdapter
from agent_builder.providers.cursor import CursorAdapter
from agent_builder.providers.opencode import OpenCodeAdapter
from agent_builder.providers.registry import AGENT_ROLES, build_registry, get_adapter, is_provider_installed

__all__ = [
    "AGENT_ROLES",
    "AuthStatus",
    "ClaudeAdapter",
    "CursorAdapter",
    "OpenCodeAdapter",
    "ProviderAdapter",
    "ProviderCapabilities",
    "ProviderCatalogEntry",
    "RunRequest",
    "RunResult",
    "build_registry",
    "get_adapter",
    "is_provider_installed",
    "load_catalog",
]
