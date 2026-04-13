from __future__ import annotations

from typing import Any

__all__ = [
    "DEFAULT_PARAM_GRID",
    "ReplaySummary",
    "load_candles",
    "lookback_window",
    "run_replay",
    "sweep",
]


def __getattr__(name: str) -> Any:
    if name in {"load_candles", "lookback_window"}:
        from . import data_loader

        return getattr(data_loader, name)
    if name in {"DEFAULT_PARAM_GRID", "sweep"}:
        from . import vectorbt_harness

        return getattr(vectorbt_harness, name)
    if name in {"ReplaySummary", "run_replay"}:
        from . import nautilus_harness

        return getattr(nautilus_harness, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
