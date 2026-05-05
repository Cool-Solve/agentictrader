from __future__ import annotations

from datetime import date, datetime
from typing import Protocol, TypedDict, runtime_checkable

import pandas as pd


class ProviderUnavailable(RuntimeError):
    """Raised when a provider cannot satisfy a request and the caller should fall back."""


class QuotePayload(TypedDict, total=False):
    symbol: str
    last_price: float | None
    previous_close: float | None
    day_high: float | None
    day_low: float | None
    volume: int | None
    day_change: float | None
    day_change_pct: float | None
    timestamp: str
    source: str


class FundamentalsPayload(TypedDict, total=False):
    symbol: str
    market_cap: float
    sector: str
    day_high: float | None
    day_low: float | None
    day_change_pct: float | None
    last_price: float | None
    previous_close: float | None


@runtime_checkable
class QuoteProvider(Protocol):
    name: str

    async def get_quote(self, symbol: str) -> QuotePayload | None:
        """Return a quote payload for the symbol, or None if not available."""


@runtime_checkable
class CandleProvider(Protocol):
    name: str

    def get_candles(
        self,
        symbol: str,
        interval: str,
        from_ts: datetime | date,
        to_ts: datetime | date,
    ) -> pd.DataFrame:
        """Return an OHLCV DataFrame with columns: timestamp, open, high, low, close, volume, open_interest."""


@runtime_checkable
class FundamentalsProvider(Protocol):
    name: str

    def get_fundamentals(self, symbol: str) -> FundamentalsPayload:
        """Return fundamentals for the symbol (market_cap, sector, OHLC snapshot)."""
