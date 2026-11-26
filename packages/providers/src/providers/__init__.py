"""Provider public API with lazy imports.

Importing a registry or provider contract must not eagerly import platform
specific adapters. LocalProvider is loaded only when Bootstrap requests it.
"""

from importlib import import_module

_EXPORTS = {
    "ToolProvider": ("providers.provider", "ToolProvider"),
    "ProviderManager": ("providers.provider_manager", "ProviderManager"),
    "LocalProvider": ("providers.local_provider", "LocalProvider"),
    "MCPProvider": ("providers.mcp_provider", "MCPProvider"),
    "Tool": ("providers.tool", "Tool"),
    "ToolRegistry": ("providers.tool_registry", "ToolRegistry"),
}

__all__ = list(_EXPORTS)


def __getattr__(name: str):
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(name)
    module_name, attribute = target
    return getattr(import_module(module_name), attribute)