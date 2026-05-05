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
from src.data.providers import QuoteProvider, get_quote_provider
from src.data.upstox_client import UpstoxAuthError

LOGGER = logging.getLogger(__name__)

router = APIRouter()

_QUOTE_TTL_SECONDS = 5.0
_quote_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_inflight: dict[str, asyncio.Event] = {}
_inflight_results: dict[str, dict[str, Any]] = {}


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
    source: Literal[
        "upstox_live",
        "upstox_ws",
        "yfinance",
        "composite",
        "snapshot",
        "stale_cache",
        "missing",
    ]


class QuotesResponse(BaseModel):
    quotes: list[Quote]
    market_open: bool
    fetched_at: str


def _coerce_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    if out != out:
        return None
    return out


def _coerce_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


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


async def _fetch_one(provider: QuoteProvider, symbol: str) -> dict[str, Any] | None:
    cached = _cached(symbol)
    if cached is not None:
        return cached

    inflight_event = _inflight.get(symbol)
    if inflight_event is not None:
        await inflight_event.wait()
        return _inflight_results.get(symbol) or _cached(symbol)

    event = asyncio.Event()
    _inflight[symbol] = event
    try:
        try:
            payload = await provider.get_quote(symbol)
        except UpstoxAuthError:
            raise
        except Exception as error:
            LOGGER.warning("Quote provider failed for %s: %s", symbol, error)
            return None

        if payload is None or payload.get("last_price") is None:
            _inflight_results.pop(symbol, None)
            return None

        payload.setdefault("symbol", symbol.upper())
        payload.setdefault("timestamp", datetime.now(UTC).isoformat())
        payload.setdefault("source", "composite")
        _remember(symbol, payload)
        _inflight_results[symbol] = payload
        return payload
    finally:
        event.set()
        _inflight.pop(symbol, None)
        _inflight_results.pop(symbol, None)


def _position_fallback(conn: sqlite3.Connection, symbols: list[str]) -> dict[str, float]:
    if not symbols:
        return {}
    import json as _json

    placeholders = ",".join("?" for _ in symbols)
    rows = conn.execute(
        f"SELECT symbol, payload FROM positions WHERE symbol IN ({placeholders})",
        tuple(s.upper() for s in symbols),
    ).fetchall()
    out: dict[str, float] = {}
    for row in rows:
        try:
            payload = _json.loads(row["payload"]) if isinstance(row["payload"], str) else {}
            price = _coerce_float(payload.get("last_price"))
            if price is not None:
                out[str(row["symbol"]).upper()] = price
        except Exception:
            pass
    return out


def _snapshot_fallback(
    conn: sqlite3.Connection, symbols: list[str], source: str = "snapshot"
) -> dict[str, dict[str, Any]]:
    fallback = load_last_quotes(conn, symbols)
    now_iso = datetime.now(UTC).isoformat()
    missing_symbols = [s for s in symbols if s.upper() not in fallback]
    pos_prices = _position_fallback(conn, missing_symbols)
    result: dict[str, dict[str, Any]] = {}
    for symbol in symbols:
        entry = fallback.get(symbol.upper())
        if entry is None:
            pos_price = pos_prices.get(symbol.upper())
            result[symbol.upper()] = {
                "symbol": symbol.upper(),
                "last_price": pos_price,
                "previous_close": None,
                "day_change": None,
                "day_change_pct": None if pos_price is None else 0.0,
                "day_high": None,
                "day_low": None,
                "volume": None,
                "timestamp": now_iso,
                "source": "missing" if pos_price is None else "stale_cache",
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
    provider = get_quote_provider()
    results: dict[str, dict[str, Any]] = {}

    async def one(symbol: str) -> None:
        try:
            payload = await _fetch_one(provider, symbol)
        except Exception:
            return
        if payload is not None:
            results[symbol.upper()] = payload

    await asyncio.gather(*(one(s) for s in symbols))
    return results


async def fetch_quotes(
    symbols: list[str], conn: sqlite3.Connection
) -> dict[str, dict[str, Any]]:
    """Shared entry point used by both the REST endpoint and the EventBus poller.

    Uses the configured QuoteProvider (composite: Upstox WS tick cache → yfinance).
    Falls back to signal_snapshots for symbols that neither live source can cover.
    """
    normalized = [s.strip().upper() for s in symbols if s.strip()]
    if not normalized:
        return {}
    live = await _fetch_live_quotes(normalized)
    missing = [s for s in normalized if s not in live]
    if missing:
        fallback = _snapshot_fallback(conn, missing, source="stale_cache")
        live.update(fallback)
    return live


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
