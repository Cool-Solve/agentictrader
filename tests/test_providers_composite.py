from __future__ import annotations

import asyncio
from datetime import date
from typing import Any

import pandas as pd
import pytest

from src.data.providers.base import (
    CandleProvider,
    FundamentalsPayload,
    FundamentalsProvider,
    ProviderUnavailable,
    QuotePayload,
    QuoteProvider,
)
from src.data.providers.composite import (
    CompositeCandleProvider,
    CompositeFundamentalsProvider,
    CompositeQuoteProvider,
)


class _Quote(QuoteProvider):
    def __init__(self, name: str, quote: QuotePayload | None = None, error: Exception | None = None) -> None:
        self.name = name
        self._quote = quote
        self._error = error
        self.calls = 0

    async def get_quote(self, symbol: str) -> QuotePayload | None:
        self.calls += 1
        if self._error is not None:
            raise self._error
        return self._quote


def test_composite_quote_uses_primary_when_fresh() -> None:
    primary = _Quote(
        "ws",
        {
            "symbol": "RELIANCE",
            "last_price": 1505.0,
            "previous_close": None,
            "day_high": None,
            "day_low": None,
            "source": "upstox_ws",
        },
    )
    enricher = _Quote(
        "yf",
        {
            "symbol": "RELIANCE",
            "last_price": 1500.0,
            "previous_close": 1490.0,
            "day_high": 1510.0,
            "day_low": 1488.0,
            "source": "yfinance",
        },
    )
    composite = CompositeQuoteProvider(primary=primary, fallbacks=(), enricher=enricher)
    quote = asyncio.run(composite.get_quote("RELIANCE"))
    assert quote is not None
    assert quote["last_price"] == 1505.0
    assert quote["source"] == "upstox_ws"
    assert quote["previous_close"] == 1490.0
    assert quote["day_high"] == 1510.0
    assert quote["day_low"] == 1488.0
    assert quote["day_change"] == pytest.approx(15.0, abs=0.01)
    assert quote["day_change_pct"] == pytest.approx((15.0 / 1490.0) * 100, abs=0.01)


def test_composite_quote_falls_through_when_primary_empty() -> None:
    primary = _Quote("ws", None)
    fallback = _Quote(
        "yf",
        {
            "symbol": "RELIANCE",
            "last_price": 1498.0,
            "previous_close": 1490.0,
            "source": "yfinance",
        },
    )
    composite = CompositeQuoteProvider(primary=primary, fallbacks=(fallback,), enricher=None)
    quote = asyncio.run(composite.get_quote("RELIANCE"))
    assert quote is not None
    assert quote["source"] == "yfinance"
    assert quote["last_price"] == 1498.0


def test_composite_quote_swallows_primary_error() -> None:
    primary = _Quote("ws", error=RuntimeError("boom"))
    fallback = _Quote("yf", {"symbol": "RELIANCE", "last_price": 1500.0, "source": "yfinance"})
    composite = CompositeQuoteProvider(primary=primary, fallbacks=(fallback,), enricher=None)
    quote = asyncio.run(composite.get_quote("RELIANCE"))
    assert quote is not None
    assert quote["last_price"] == 1500.0


class _Candle(CandleProvider):
    def __init__(self, name: str, frame: pd.DataFrame | None = None, error: Exception | None = None) -> None:
        self.name = name
        self._frame = frame
        self._error = error
        self.calls = 0

    def get_candles(self, symbol: str, interval: str, from_ts, to_ts) -> pd.DataFrame:
        self.calls += 1
        if self._error is not None:
            raise self._error
        return self._frame if self._frame is not None else pd.DataFrame()


def test_composite_candle_returns_first_non_empty() -> None:
    first = _Candle("empty", pd.DataFrame())
    frame = pd.DataFrame({
        "timestamp": pd.to_datetime(["2026-01-09T09:15:00Z"]),
        "open": [100.0],
        "high": [101.0],
        "low": [99.0],
        "close": [100.5],
        "volume": [1000],
        "open_interest": [0],
    })
    second = _Candle("yf", frame)
    composite = CompositeCandleProvider(providers=(first, second))
    result = composite.get_candles("RELIANCE", "1d", date(2026, 1, 1), date(2026, 1, 10))
    assert not result.empty
    assert first.calls == 1
    assert second.calls == 1


def test_composite_candle_raises_when_all_fail() -> None:
    first = _Candle("yf", error=ProviderUnavailable("down"))
    second = _Candle("upstox", error=ProviderUnavailable("also down"))
    composite = CompositeCandleProvider(providers=(first, second))
    with pytest.raises(ProviderUnavailable):
        composite.get_candles("RELIANCE", "1d", date(2026, 1, 1), date(2026, 1, 10))


class _Fundamentals(FundamentalsProvider):
    def __init__(self, name: str, payload: FundamentalsPayload | None = None, error: Exception | None = None) -> None:
        self.name = name
        self._payload = payload
        self._error = error

    def get_fundamentals(self, symbol: str) -> FundamentalsPayload:
        if self._error is not None:
            raise self._error
        assert self._payload is not None
        return self._payload


def test_composite_fundamentals_falls_through_on_unavailable() -> None:
    first = _Fundamentals("a", error=ProviderUnavailable("no"))
    second = _Fundamentals(
        "b",
        {
            "symbol": "RELIANCE",
            "market_cap": 1.0,
            "sector": "Energy",
            "day_high": None,
            "day_low": None,
            "day_change_pct": None,
            "last_price": None,
            "previous_close": None,
        },
    )
    composite = CompositeFundamentalsProvider(providers=(first, second))
    result = composite.get_fundamentals("RELIANCE")
    assert result["sector"] == "Energy"
