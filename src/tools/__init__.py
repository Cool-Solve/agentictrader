from __future__ import annotations

from importlib import import_module
from typing import Any

from .base import BudgetExceeded, ToolError, ToolRegistry, ToolResult

_MODULE_EXPORTS = {
    "backtest_lite",
    "code",
    "macro",
    "memory",
    "nse",
    "risk_lenses",
    "social",
    "vision",
    "web",
}
_REGISTRY_MODULES = ("nse", "macro", "memory", "vision", "backtest_lite", "web", "code", "risk_lenses", "social")
_registry: ToolRegistry | None = None


def _load_tool_module(name: str) -> Any:
    module = import_module(f"{__name__}.{name}")
    globals()[name] = module
    return module


def _build_registry() -> ToolRegistry:
    global _registry
    if _registry is None:
        registry = ToolRegistry()
        for module_name in _REGISTRY_MODULES:
            _load_tool_module(module_name).register_tools(registry)
        _registry = registry
    return _registry


def __getattr__(name: str) -> Any:
    if name == "registry":
        value = _build_registry()
        globals()[name] = value
        return value
    if name in _MODULE_EXPORTS:
        return _load_tool_module(name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "BudgetExceeded",
    "ToolError",
    "ToolRegistry",
    "ToolResult",
    "backtest_lite",
    "code",
    "macro",
    "memory",
    "nse",
    "registry",
    "risk_lenses",
    "social",
    "vision",
    "web",
]
