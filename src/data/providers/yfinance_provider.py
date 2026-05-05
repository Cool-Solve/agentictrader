from __future__ import annotations

import asyncio
import logging
import random
import threading
import time
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pandas as pd

from src.config import settings
from src.data.providers.base import (
    CandleProvider,
    FundamentalsPayload,
    FundamentalsProvider,
    ProviderUnavailable,
    QuotePayload,
    QuoteProvider,
)

LOGGER = logging.getLogger(__name__)

_YF_INTERVAL_MAP: dict[str, str] = {
    "1m": "1m",
    "1min": "1m",
    "1minute": "1m",
    "5m": "5m",
    "5min": "5m",
    "5minute": "5m",
    "15m": "15m",
    "15min": "15m",
    "15minute": "15m",
    "30m": "30m",
    "60m": "60m",
    "1h": "60m",
    "1d": "1d",
    "1day": "1d",
    "day": "1d",
    "1wk": "1wk",
    "1w": "1wk",
    "1mo": "1mo",
}


def _yf_ticker(symbol: str) -> str:
    core = symbol.split("|")[-1].upper()
    if "." in core:
        return core
    return f"{core}.NS"


class _Throttle:
    def __init__(self, rps: float) -> None:
        self._min_interval = 1.0 / max(rps, 0.1)
        self._last_call = 0.0
        self._lock = threading.Lock()

    def acquire(self) -> None:
        with self._lock:
            now = time.monotonic()
            wait = self._min_interval - (now - self._last_call)
            if wait > 0:
                time.sleep(wait + random.uniform(0.0, 0.3))
            self._last_call = time.monotonic()


class _TTLCache:
    def __init__(self) -> None:
        self._store: dict[Any, tuple[float, Any]] = {}
        self._lock = threading.Lock()

    def get(self, key: Any) -> Any | None:
        with self._lock:
            entry = self._store.get(key)
        if entry is None:
            return None
        expires_at, value = entry
        if expires_at <= time.monotonic():
            return None
        return value

    def set(self, key: Any, value: Any, ttl_seconds: float) -> None:
        with self._lock:
            self._store[key] = (time.monotonic() + ttl_seconds, value)


_throttle = _Throttle(settings.YFINANCE_THROTTLE_RPS)
_quote_cache = _TTLCache()
_candle_cache = _TTLCache()
_fundamentals_cache = _TTLCache()


def _fetch_fast_info(ticker_symbol: str) -> dict[str, Any]:
    import yfinance as yf

    _throttle.acquire()
    ticker = yf.Ticker(ticker_symbol)
    info = getattr(ticker, "fast_info", None)
    if info is None:
        return {}
    if hasattr(info, "to_dict") and callable(info.to_dict):
        try:
            return dict(info.to_dict())
        except Exception:
            pass
    out: dict[str, Any] = {}
    for key in ("last_price", "previous_close", "day_high", "day_low", "last_volume", "ten_day_average_volume"):
        try:
            value = getattr(info, key, None)
            if value is not None:
                out[key] = value
        except Exception:
            continue
    return out


def _fetch_info(ticker_symbol: str) -> dict[str, Any]:
    import yfinance as yf

    _throttle.acquire()
    ticker = yf.Ticker(ticker_symbol)
    info = getattr(ticker, "info", None)
    return dict(info) if isinstance(info, dict) else {}


def _fetch_history(
    ticker_symbol: str,
    interval: str,
    start: date,
    end: date,
) -> pd.DataFrame:
    import yfinance as yf

    _throttle.acquire()
    ticker = yf.Ticker(ticker_symbol)
    return ticker.history(start=start, end=end + timedelta(days=1), interval=interval, auto_adjust=False)


class YFinanceQuoteProvider(QuoteProvider):
    name = "yfinance"

    def __init__(self, *, cache_ttl_seconds: float | None = None) -> None:
        self._cache_ttl = float(cache_ttl_seconds or settings.YFINANCE_INTRADAY_CACHE_TTL_SECONDS)

    async def get_quote(self, symbol: str) -> QuotePayload | None:
        ticker_symbol = _yf_ticker(symbol)
        cached = _quote_cache.get(ticker_symbol)
        if cached is not None:
            return _apply_symbol(cached, symbol)
        try:
            info = await asyncio.to_thread(_fetch_fast_info, ticker_symbol)
        except Exception as error:
            LOGGER.warning("yfinance quote for %s failed: %s", ticker_symbol, error)
            return None
        last_price = _to_float(info.get("last_price") or info.get("lastPrice"))
        if last_price is None:
            return None
        previous_close = _to_float(info.get("previous_close") or info.get("previousClose"))
        day_high = _to_float(info.get("day_high") or info.get("dayHigh"))
        day_low = _to_float(info.get("day_low") or info.get("dayLow"))
        volume = _to_int(info.get("last_volume") or info.get("lastVolume"))
        day_change = None
        day_change_pct = None
        if previous_close:
            day_change = round(last_price - previous_close, 4)
            day_change_pct = round(((last_price - previous_close) / previous_close) * 100, 4)
        payload: QuotePayload = {
            "symbol": symbol.upper(),
            "last_price": last_price,
            "previous_close": previous_close,
            "day_high": day_high,
            "day_low": day_low,
            "volume": volume,
            "day_change": day_change,
            "day_change_pct": day_change_pct,
            "timestamp": datetime.now(UTC).isoformat(),
            "source": "yfinance",
        }
        _quote_cache.set(ticker_symbol, payload, self._cache_ttl)
        return payload


class YFinanceCandleProvider(CandleProvider):
    name = "yfinance"

    def get_candles(
        self,
        symbol: str,
        interval: str,
        from_ts: datetime | date,
        to_ts: datetime | date,
    ) -> pd.DataFrame:
        yf_interval = _YF_INTERVAL_MAP.get(interval.lower())
        if yf_interval is None:
            raise ValueError(f"Unsupported interval {interval!r} for yfinance.")
        start = from_ts.date() if isinstance(from_ts, datetime) else from_ts
        end = to_ts.date() if isinstance(to_ts, datetime) else to_ts
        ticker_symbol = _yf_ticker(symbol)
        ttl = (
            settings.YFINANCE_INTRADAY_CACHE_TTL_SECONDS
            if yf_interval != "1d"
            else settings.YFINANCE_DAILY_CACHE_TTL_SECONDS
        )
        cache_key = (ticker_symbol, yf_interval, start.isoformat(), end.isoformat())
        cached = _candle_cache.get(cache_key)
        if cached is not None:
            return cached.copy()
        try:
            history = _fetch_history(ticker_symbol, yf_interval, start, end)
        except Exception as error:
            raise ProviderUnavailable(f"yfinance history failed for {ticker_symbol}: {error}") from error
        frame = _normalize_history(history)
        _candle_cache.set(cache_key, frame, ttl)
        return frame.copy()


class YFinanceFundamentalsProvider(FundamentalsProvider):
    name = "yfinance"

    def __init__(self, *, cache_ttl_seconds: float = 3600.0) -> None:
        self._cache_ttl = float(cache_ttl_seconds)

    def get_fundamentals(self, symbol: str) -> FundamentalsPayload:
        ticker_symbol = _yf_ticker(symbol)
        cached = _fundamentals_cache.get(ticker_symbol)
        if cached is not None:
            return {**cached, "symbol": symbol.upper()}
        try:
            info = _fetch_info(ticker_symbol)
        except Exception as error:
            raise ProviderUnavailable(f"yfinance info failed for {ticker_symbol}: {error}") from error
        try:
            fast = _fetch_fast_info(ticker_symbol)
        except Exception:
            fast = {}
        last_price = _to_float(fast.get("last_price") or fast.get("lastPrice"))
        previous_close = _to_float(fast.get("previous_close") or fast.get("previousClose"))
        day_high = _to_float(fast.get("day_high") or fast.get("dayHigh"))
        day_low = _to_float(fast.get("day_low") or fast.get("dayLow"))
        day_change_pct = None
        if last_price is not None and previous_close:
            day_change_pct = round(((last_price - previous_close) / previous_close) * 100, 6)
        payload: FundamentalsPayload = {
            "symbol": symbol.upper(),
            "market_cap": float(info.get("marketCap") or 0.0),
            "sector": str(info.get("sectorDisp") or info.get("sector") or "unknown"),
            "day_high": day_high,
            "day_low": day_low,
            "day_change_pct": day_change_pct,
            "last_price": last_price,
            "previous_close": previous_close,
        }
        _fundamentals_cache.set(ticker_symbol, dict(payload), self._cache_ttl)
        return payload


def _normalize_history(history: pd.DataFrame) -> pd.DataFrame:
    if history is None or history.empty:
        return pd.DataFrame(
            columns=["timestamp", "open", "high", "low", "close", "volume", "open_interest"]
        )
    frame = history.reset_index()
    ts_col = next(
        (col for col in ("Datetime", "Date", "index") if col in frame.columns),
        frame.columns[0],
    )
    frame = frame.rename(
        columns={
            ts_col: "timestamp",
            "Open": "open",
            "High": "high",
            "Low": "low",
            "Close": "close",
            "Volume": "volume",
        }
    )
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True)
    for column in ("open", "high", "low", "close", "volume"):
        if column in frame.columns:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
        else:
            frame[column] = pd.NA
    frame["open_interest"] = pd.NA
    frame = frame[["timestamp", "open", "high", "low", "close", "volume", "open_interest"]]
    return frame.dropna(subset=["timestamp", "open", "high", "low", "close"]).sort_values("timestamp").reset_index(drop=True)


def _apply_symbol(payload: QuotePayload, symbol: str) -> QuotePayload:
    return {**payload, "symbol": symbol.upper()}


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    if out != out:  # NaN guard
        return None
    return out


def _to_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
