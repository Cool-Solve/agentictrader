from __future__ import annotations

import asyncio
import logging
import sqlite3
import time
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from dashboard_v2.server.deps import get_db
from dashboard_v2.server.routers.watchlist import get_effective_watchlist
from src.config import settings
from src.dashboard.queries import load_last_quotes
from src.data.upstox_client import UpstoxAuthError, UpstoxClient

LOGGER = logging.getLogger(__name__)

router = APIRouter()

_QUOTE_TTL_SECONDS = 3.0
_quote_cache: dict[str, tuple[float, dict[str, Any]]] = {}


class Quote(BaseModel):
    symbol: str
    last_price: float | None = None
    previous_close: float | None = None
    day_change: float | None = None
    day_change_pct: float | None = None
    day_high: float | None = None
    day_low: float | None = None
    volume: int | None = None
    timestamp: str
    source: Literal["upstox_live", "snapshot", "stale_cache", "missing"]


class QuotesResponse(BaseModel):
    quotes: list[Quote]
    market_open: bool
    fetched_at: str


def _coerce_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _coerce_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _extract_quote_fields(raw: dict[str, Any]) -> dict[str, Any]:
    ohlc = raw.get("ohlc") if isinstance(raw.get("ohlc"), dict) else {}
    last_price = _coerce_float(raw.get("last_price") or raw.get("ltp") or raw.get("lastPrice"))
    previous_close = _coerce_float(
        ohlc.get("close") or raw.get("previous_close") or raw.get("prev_close") or raw.get("cp")
    )
    day_high = _coerce_float(ohlc.get("high") or raw.get("high") or raw.get("dayHigh"))
    day_low = _coerce_float(ohlc.get("low") or raw.get("low") or raw.get("dayLow"))
    volume = _coerce_int(raw.get("volume") or raw.get("vtt"))
    day_change = None
    day_change_pct = None
    if last_price is not None and previous_close:
        day_change = round(last_price - previous_close, 4)
        day_change_pct = round(((last_price - previous_close) / previous_close) * 100, 4)
    return {
        "last_price": last_price,
        "previous_close": previous_close,
        "day_high": day_high,
        "day_low": day_low,
        "volume": volume,
        "day_change": day_change,
        "day_change_pct": day_change_pct,
    }


def _cached(symbol: str) -> dict[str, Any] | None:
    entry = _quote_cache.get(symbol)
    if entry is None:
        return None
    expires_at, quote = entry
    if expires_at <= time.monotonic():
        return None
    return quote


def _remember(symbol: str, quote: dict[str, Any]) -> None:
    _quote_cache[symbol] = (time.monotonic() + _QUOTE_TTL_SECONDS, quote)


def _fetch_one(client: UpstoxClient, symbol: str) -> dict[str, Any]:
    cached = _cached(symbol)
    if cached is not None:
        return cached
    try:
        raw = client.get_full_market_quote(symbol)
    except UpstoxAuthError as error:
        LOGGER.warning("Upstox auth error fetching %s: %s", symbol, error)
        raise
    except Exception as error:  # network / parsing
        LOGGER.warning("Upstox error fetching %s: %s", symbol, error)
        raise
    fields = _extract_quote_fields(raw if isinstance(raw, dict) else {})
    quote = {
        "symbol": symbol.upper(),
        **fields,
        "timestamp": datetime.now(UTC).isoformat(),
        "source": "upstox_live",
    }
    _remember(symbol, quote)
    return quote


def _snapshot_fallback(
    conn: sqlite3.Connection, symbols: list[str], source: str = "snapshot"
) -> dict[str, dict[str, Any]]:
    fallback = load_last_quotes(conn, symbols)
    now_iso = datetime.now(UTC).isoformat()
    result: dict[str, dict[str, Any]] = {}
    for symbol in symbols:
        entry = fallback.get(symbol.upper())
        if entry is None:
            result[symbol.upper()] = {
                "symbol": symbol.upper(),
                "last_price": None,
                "previous_close": None,
                "day_change": None,
                "day_change_pct": None,
                "day_high": None,
                "day_low": None,
                "volume": None,
                "timestamp": now_iso,
                "source": "missing",
            }
            continue
        last_price = _coerce_float(entry.get("last_price"))
        day_change_pct = _coerce_float(entry.get("day_change_pct"))
        previous_close = None
        if last_price is not None and day_change_pct:
            previous_close = round(last_price / (1 + day_change_pct / 100.0), 4)
        result[symbol.upper()] = {
            "symbol": symbol.upper(),
            "last_price": last_price,
            "previous_close": previous_close,
            "day_change": None if (last_price is None or previous_close is None) else round(last_price - previous_close, 4),
            "day_change_pct": day_change_pct,
            "day_high": _coerce_float(entry.get("day_high")),
            "day_low": _coerce_float(entry.get("day_low")),
            "volume": None,
            "timestamp": entry.get("generated_at") or now_iso,
            "source": source,
        }
    return result


def _live_enabled() -> bool:
    return bool(settings.LIVE and settings.CANARY)


async def _fetch_live_quotes(symbols: list[str]) -> dict[str, dict[str, Any]]:
    client = UpstoxClient()
    results: dict[str, dict[str, Any]] = {}
    try:
        async def one(symbol: str) -> None:
            try:
                results[symbol.upper()] = await asyncio.to_thread(_fetch_one, client, symbol)
            except Exception:
                pass

        await asyncio.gather(*(one(s) for s in symbols))
    finally:
        close = getattr(client, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                pass
    return results


async def fetch_quotes(
    symbols: list[str], conn: sqlite3.Connection
) -> dict[str, dict[str, Any]]:
    """Shared entry point used by both the REST endpoint and the EventBus poller."""
    normalized = [s.strip().upper() for s in symbols if s.strip()]
    if not normalized:
        return {}
    if _live_enabled():
        live = await _fetch_live_quotes(normalized)
        missing = [s for s in normalized if s not in live]
        if missing:
            fallback = _snapshot_fallback(conn, missing, source="stale_cache")
            live.update(fallback)
        return live
    return _snapshot_fallback(conn, normalized, source="snapshot")


def _is_market_open(now: datetime | None = None) -> bool:
    now = now or datetime.now(UTC)
    ist_hour = (now.hour + 5) % 24
    ist_minute = now.minute + 30
    if ist_minute >= 60:
        ist_hour = (ist_hour + 1) % 24
        ist_minute -= 60
    open_minutes = 9 * 60 + 15
    close_minutes = 15 * 60 + 30
    total = ist_hour * 60 + ist_minute
    weekday = now.weekday()
    return weekday < 5 and open_minutes <= total <= close_minutes


@router.get("/quotes", response_model=QuotesResponse)
async def get_quotes(
    symbols: str | None = Query(None, description="Comma-separated symbols"),
    conn: sqlite3.Connection = Depends(get_db),
) -> QuotesResponse:
    if symbols:
        symbol_list = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    else:
        symbol_list = get_effective_watchlist()
    quote_map = await fetch_quotes(symbol_list, conn)
    quotes = [Quote(**quote_map[s]) for s in symbol_list if s in quote_map]
    return QuotesResponse(
        quotes=quotes,
        market_open=_is_market_open(),
        fetched_at=datetime.now(UTC).isoformat(),
    )
