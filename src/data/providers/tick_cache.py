from __future__ import annotations

import asyncio
import threading
from datetime import UTC, datetime
from typing import Iterable

from src.data.upstox_client import Tick


class TickCacheStore:
    """Process-global cache of the most recent tick per symbol.

    Writers (e.g. the WebSocket supervisor) call `set()` on every tick.
    Readers (the `UpstoxWsQuoteProvider`) call `get()` with a freshness
    window and receive the last tick only if it is still fresh enough.
    """

    def __init__(self) -> None:
        self._ticks: dict[str, Tick] = {}
        self._lock = threading.Lock()

    def set(self, symbol: str, tick: Tick) -> None:
        key = symbol.upper()
        with self._lock:
            self._ticks[key] = tick

    def set_many(self, ticks: Iterable[tuple[str, Tick]]) -> None:
        with self._lock:
            for symbol, tick in ticks:
                self._ticks[symbol.upper()] = tick

    def get(self, symbol: str, *, max_age_seconds: float) -> Tick | None:
        key = symbol.upper()
        with self._lock:
            tick = self._ticks.get(key)
        if tick is None:
            return None
        tick_ts = tick.timestamp
        if tick_ts.tzinfo is None:
            tick_ts = tick_ts.replace(tzinfo=UTC)
        age = (datetime.now(UTC) - tick_ts).total_seconds()
        if age > max_age_seconds:
            return None
        return tick

    def snapshot(self) -> dict[str, Tick]:
        with self._lock:
            return dict(self._ticks)

    def clear(self) -> None:
        with self._lock:
            self._ticks.clear()


_default_store: TickCacheStore | None = None
_default_store_lock = asyncio.Lock() if False else None  # avoid module-load-time event loop


def get_tick_cache() -> TickCacheStore:
    """Return the process-wide tick cache (created on first call)."""
    global _default_store
    if _default_store is None:
        _default_store = TickCacheStore()
    return _default_store


def reset_tick_cache_for_testing() -> None:
    global _default_store
    _default_store = None
