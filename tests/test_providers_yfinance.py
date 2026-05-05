from __future__ import annotations

import asyncio
from datetime import date
from typing import Any

import pandas as pd
import pytest

from src.data.providers import yfinance_provider
from src.data.providers.yfinance_provider import (
    YFinanceCandleProvider,
    YFinanceFundamentalsProvider,
    YFinanceQuoteProvider,
    _yf_ticker,
)


def test_yf_ticker_adds_ns_suffix_for_nse_symbol() -> None:
    assert _yf_ticker("RELIANCE") == "RELIANCE.NS"


def test_yf_ticker_preserves_dot_suffix() -> None:
    assert _yf_ticker("RELIANCE.NS") == "RELIANCE.NS"


def test_yf_ticker_strips_pipe_prefix() -> None:
    assert _yf_ticker("NSE_EQ|RELIANCE") == "RELIANCE.NS"


def test_quote_provider_returns_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    yfinance_provider._quote_cache = yfinance_provider._TTLCache()

    def fake_fast_info(ticker_symbol: str) -> dict[str, Any]:
        assert ticker_symbol == "RELIANCE.NS"
        return {
            "last_price": 1512.5,
            "previous_close": 1500.0,
            "day_high": 1520.0,
            "day_low": 1495.0,
            "last_volume": 250000,
        }

    monkeypatch.setattr(yfinance_provider, "_fetch_fast_info", fake_fast_info)
    provider = YFinanceQuoteProvider(cache_ttl_seconds=10.0)
    quote = asyncio.run(provider.get_quote("RELIANCE"))
    assert quote is not None
    assert quote["last_price"] == 1512.5
    assert quote["previous_close"] == 1500.0
    assert quote["day_high"] == 1520.0
    assert quote["source"] == "yfinance"
    assert quote["day_change"] == pytest.approx(12.5, abs=0.001)


def test_quote_provider_returns_none_when_last_price_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    yfinance_provider._quote_cache = yfinance_provider._TTLCache()

    def fake_fast_info(ticker_symbol: str) -> dict[str, Any]:
        return {"previous_close": 1500.0}

    monkeypatch.setattr(yfinance_provider, "_fetch_fast_info", fake_fast_info)
    provider = YFinanceQuoteProvider()
    assert asyncio.run(provider.get_quote("RELIANCE")) is None


def test_candle_provider_normalizes_history(monkeypatch: pytest.MonkeyPatch) -> None:
    yfinance_provider._candle_cache = yfinance_provider._TTLCache()

    def fake_history(ticker_symbol: str, interval: str, start: date, end: date) -> pd.DataFrame:
        assert ticker_symbol == "RELIANCE.NS"
        assert interval == "1d"
        return pd.DataFrame(
            {
                "Open": [1500.0, 1510.0],
                "High": [1520.0, 1515.0],
                "Low": [1495.0, 1505.0],
                "Close": [1510.0, 1512.0],
                "Volume": [100000, 120000],
            },
            index=pd.to_datetime(["2026-01-08", "2026-01-09"]),
        )

    monkeypatch.setattr(yfinance_provider, "_fetch_history", fake_history)
    provider = YFinanceCandleProvider()
    frame = provider.get_candles("RELIANCE", "1d", date(2026, 1, 8), date(2026, 1, 9))
    assert not frame.empty
    assert list(frame.columns) == ["timestamp", "open", "high", "low", "close", "volume", "open_interest"]
    assert len(frame) == 2
    assert frame.iloc[-1]["close"] == 1512.0


def test_fundamentals_provider_builds_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    yfinance_provider._fundamentals_cache = yfinance_provider._TTLCache()

    monkeypatch.setattr(
        yfinance_provider,
        "_fetch_info",
        lambda sym: {"marketCap": 10_000_000_000, "sectorDisp": "Energy"},
    )
    monkeypatch.setattr(
        yfinance_provider,
        "_fetch_fast_info",
        lambda sym: {"last_price": 1512.5, "previous_close": 1500.0, "day_high": 1520.0, "day_low": 1495.0},
    )
    provider = YFinanceFundamentalsProvider()
    payload = provider.get_fundamentals("RELIANCE")
    assert payload["market_cap"] == 10_000_000_000
    assert payload["sector"] == "Energy"
    assert payload["last_price"] == 1512.5
    assert payload["day_change_pct"] == pytest.approx((12.5 / 1500.0) * 100, abs=0.01)
