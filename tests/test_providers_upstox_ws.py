from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from src.data.providers.tick_cache import TickCacheStore
from src.data.providers.upstox_ws import UpstoxWsQuoteProvider
from src.data.upstox_client import Tick


def _tick(price: float, *, age_seconds: float = 0.0) -> Tick:
    return Tick(
        instrument_key="NSE_EQ|RELIANCE",
        symbol="RELIANCE",
        last_price=price,
        timestamp=datetime.now(UTC) - timedelta(seconds=age_seconds),
        volume=50,
    )


def test_returns_quote_for_fresh_tick() -> None:
    store = TickCacheStore()
    store.set("RELIANCE", _tick(1500.0))
    provider = UpstoxWsQuoteProvider(cache=store, max_age_seconds=10.0)
    quote = asyncio.run(provider.get_quote("RELIANCE"))
    assert quote is not None
    assert quote["last_price"] == 1500.0
    assert quote["source"] == "upstox_ws"
    assert quote["previous_close"] is None


def test_returns_none_when_tick_stale() -> None:
    store = TickCacheStore()
    store.set("RELIANCE", _tick(1500.0, age_seconds=60.0))
    provider = UpstoxWsQuoteProvider(cache=store, max_age_seconds=5.0)
    assert asyncio.run(provider.get_quote("RELIANCE")) is None


def test_returns_none_when_cache_empty() -> None:
    store = TickCacheStore()
    provider = UpstoxWsQuoteProvider(cache=store, max_age_seconds=10.0)
    assert asyncio.run(provider.get_quote("RELIANCE")) is None
