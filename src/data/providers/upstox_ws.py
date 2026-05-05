from __future__ import annotations

from datetime import UTC

from src.data.providers.base import QuotePayload, QuoteProvider
from src.data.providers.tick_cache import TickCacheStore, get_tick_cache


class UpstoxWsQuoteProvider(QuoteProvider):
    """Quote provider that serves the last WebSocket tick for a symbol.

    Produces only `last_price`, `volume`, and `timestamp`. The composite
    provider is responsible for merging in previous_close / day high / day low
    from a lower-frequency source (e.g. yfinance fast_info cached for minutes).
    """

    name = "upstox_ws"

    def __init__(
        self,
        *,
        cache: TickCacheStore | None = None,
        max_age_seconds: float = 5.0,
    ) -> None:
        self._cache = cache or get_tick_cache()
        self._max_age_seconds = float(max_age_seconds)

    async def get_quote(self, symbol: str) -> QuotePayload | None:
        tick = self._cache.get(symbol, max_age_seconds=self._max_age_seconds)
        if tick is None:
            return None
        ts = tick.timestamp
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=UTC)
        return {
            "symbol": symbol.upper(),
            "last_price": float(tick.last_price),
            "previous_close": None,
            "day_high": None,
            "day_low": None,
            "volume": tick.volume,
            "day_change": None,
            "day_change_pct": None,
            "timestamp": ts.isoformat(),
            "source": "upstox_ws",
        }
