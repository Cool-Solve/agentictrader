from __future__ import annotations

import asyncio
import logging
import sqlite3
import time
from datetime import UTC, date, datetime, timedelta
from typing import Any, Callable

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from dashboard_v2.server.deps import get_db
from dashboard_v2.server.routers.quotes import Quote, fetch_quotes
from src.dashboard.queries import (
    connect,
    load_latest_debate_for_symbol,
    load_news_page,
    load_positions_table,
    load_signal_details,
)
from src.data.providers import get_candle_provider
from src.tools.cache_reader import TOOL_TTLS, read_cached

LOGGER = logging.getLogger(__name__)

router = APIRouter()

_TRACKED_TOOLS: tuple[str, ...] = (
    "options_chain",
    "put_call_ratio",
    "delivery_percentage",
    "corporate_actions",
    "india_vix",
    "fundamentals",
    "chart_vision",
    "web_search",
    "quick_backtest",
    "correlation_check",
    "position_heat",
)
_EXPENSIVE_TOOLS: frozenset[str] = frozenset({"chart_vision", "web_search"})
_CHEAP_BACKGROUND_TOOLS: tuple[str, ...] = (
    "options_chain",
    "put_call_ratio",
    "india_vix",
    "fundamentals",
)

_candles_cache: dict[tuple[str, str, int, int | None], tuple[float, dict[str, Any]]] = {}
_CANDLES_TTL_SECONDS = 60.0


class ToolCacheEntry(BaseModel):
    tool: str
    payload: Any
    cached_at: str | None
    ttl_seconds: int | None
    stale: bool
    source: str


class StockDetail(BaseModel):
    symbol: str
    fetched_at: str
    quote: Quote | None
    signal: dict[str, Any]
    position: dict[str, Any] | None
    news: list[dict[str, Any]]
    latest_debate: dict[str, Any] | None
    tools: dict[str, ToolCacheEntry]
    refresh_hints: dict[str, str]


def _position_for(symbol: str, positions: list[dict[str, Any]]) -> dict[str, Any] | None:
    symbol_upper = symbol.upper()
    for row in positions:
        if str(row.get("symbol", "")).upper() == symbol_upper:
            return row
    return None


def _read_all_tools(symbol: str, tool_calls: list[dict[str, Any]] | None) -> dict[str, ToolCacheEntry]:
    tools: dict[str, ToolCacheEntry] = {}
    for tool in _TRACKED_TOOLS:
        entry = read_cached(tool, symbol, tool_calls=tool_calls)
        tools[tool] = ToolCacheEntry(**entry)
    return tools


def _refresh_hints(tools: dict[str, ToolCacheEntry]) -> dict[str, str]:
    hints: dict[str, str] = {}
    for name, entry in tools.items():
        if entry.payload is None:
            hints[name] = "missing"
        elif entry.stale:
            hints[name] = "stale"
        else:
            hints[name] = "fresh"
    return hints


def _refresh_background_tools(app: Any, symbol: str, stale_tools: list[str]) -> None:
    """Run cheap tools synchronously (called in a thread); broadcast tool_cache_update on success."""
    bus = getattr(getattr(app, "state", None), "event_bus", None)
    for tool in stale_tools:
        if tool not in _CHEAP_BACKGROUND_TOOLS:
            continue
        try:
            _invoke_tool(tool, symbol, confirmed=False)
        except Exception as error:  # pragma: no cover - defensive
            LOGGER.warning("Background refresh %s for %s failed: %s", tool, symbol, error)
            continue
        if bus is not None and hasattr(bus, "broadcast_tool_cache"):
            try:
                bus.broadcast_tool_cache(symbol, tool)
            except Exception:
                pass


def _invoke_tool(tool: str, symbol: str, *, confirmed: bool) -> dict[str, Any]:
    """Call a registered tool and return a ToolCacheEntry-shaped dict."""
    if tool in _EXPENSIVE_TOOLS and not confirmed:
        raise HTTPException(
            status_code=409,
            detail={"error": "expensive_tool_requires_confirm", "tool": tool},
        )
    symbol = symbol.upper()
    if tool == "options_chain":
        from src.tools.nse import options_chain
        result = options_chain(symbol)
    elif tool == "put_call_ratio":
        from src.tools.nse import put_call_ratio
        result = put_call_ratio(symbol)
    elif tool == "delivery_percentage":
        from src.tools.nse import delivery_percentage
        result = delivery_percentage(symbol)
    elif tool == "corporate_actions":
        from src.tools.nse import corporate_actions
        result = corporate_actions([symbol])
    elif tool == "india_vix":
        from src.tools.nse import india_vix
        result = india_vix()
    elif tool == "fundamentals":
        from src.signals.fundamentals import fetch as fetch_fundamentals
        view = fetch_fundamentals(symbol)
        return {
            "tool": tool,
            "payload": view.model_dump(mode="json"),
            "cached_at": str(view.generated_at) if view.generated_at else None,
            "ttl_seconds": TOOL_TTLS.get(tool),
            "stale": False,
            "source": "fundamentals_cache",
        }
    elif tool == "chart_vision":
        from src.tools.vision import chart_vision
        result = chart_vision(symbol, timeframe="1d")
    elif tool == "web_search":
        from src.tools.web import web_search
        result = web_search(f"{symbol} NSE India latest news analysis")
    elif tool == "quick_backtest":
        from src.tools.backtest_lite import quick_backtest
        result = quick_backtest({"fast": 9, "slow": 21}, symbol)
    elif tool == "correlation_check":
        from src.tools.risk_lenses import correlation_check
        with closing_connect() as conn:
            positions = load_positions_table(conn)
        result = correlation_check(symbol, positions)
    elif tool == "position_heat":
        from src.tools.risk_lenses import position_heat
        with closing_connect() as conn:
            positions = load_positions_table(conn)
        stops = {
            str(p.get("symbol", "")).upper(): float(p.get("stop_loss") or 0.0)
            for p in positions
            if p.get("stop_loss")
        }
        equity = 0.0
        for pos in positions:
            equity += float(pos.get("market_value") or 0.0)
        result = position_heat(positions, stops, equity or 1.0)
    else:
        raise HTTPException(status_code=404, detail=f"Unknown tool {tool!r}")

    payload = result.value
    return {
        "tool": tool,
        "payload": payload,
        "cached_at": result.timestamp.isoformat() if hasattr(result, "timestamp") else None,
        "ttl_seconds": TOOL_TTLS.get(tool),
        "stale": False,
        "source": "fresh",
    }


def closing_connect() -> Any:
    from contextlib import closing
    return closing(connect())


@router.get("/stock/{symbol}", response_model=StockDetail)
async def get_stock_detail(
    symbol: str,
    request: Request,
    background_tasks: BackgroundTasks,
    conn: sqlite3.Connection = Depends(get_db),
) -> StockDetail:
    symbol = symbol.strip().upper()
    if not symbol:
        raise HTTPException(status_code=400, detail="Symbol is required")

    signal = load_signal_details(conn, symbol)
    positions = load_positions_table(conn)
    position = _position_for(symbol, positions)
    news_page = load_news_page(conn, symbol=symbol, page=1, page_size=20)
    news_items = news_page.get("items", [])
    latest_debate = load_latest_debate_for_symbol(conn, symbol)
    tool_calls = latest_debate.get("tool_calls") if latest_debate else None
    tools = _read_all_tools(symbol, tool_calls)
    hints = _refresh_hints(tools)
    quote_map = await fetch_quotes([symbol], conn)
    quote_data = quote_map.get(symbol)
    quote = Quote(**quote_data) if quote_data else None

    stale_cheap = [
        name
        for name in _CHEAP_BACKGROUND_TOOLS
        if hints.get(name) in {"stale", "missing"}
    ]
    if stale_cheap:
        background_tasks.add_task(
            _refresh_background_tools, request.app, symbol, stale_cheap
        )

    return StockDetail(
        symbol=symbol,
        fetched_at=datetime.now(UTC).isoformat(),
        quote=quote,
        signal=signal,
        position=position,
        news=news_items,
        latest_debate=latest_debate,
        tools=tools,
        refresh_hints=hints,
    )


@router.get("/stock/{symbol}/candles")
def get_stock_candles(
    symbol: str,
    lookback: int = Query(120, ge=1, le=2000),
    interval: str = Query("day"),
    days: int | None = Query(None, ge=1, le=400),
) -> dict[str, Any]:
    symbol = symbol.strip().upper()
    if not symbol:
        raise HTTPException(status_code=400, detail="Symbol is required")
    key = (symbol, interval, lookback, days)
    entry = _candles_cache.get(key)
    if entry is not None and entry[0] > time.monotonic():
        return entry[1]

    if days is not None:
        date_range_days = days
    elif interval in ("1m", "1min", "1minute"):
        date_range_days = max(lookback // 375 + 1, 2)
    elif interval in ("5m", "5min", "5minute"):
        date_range_days = max(lookback // 75 + 1, 2)
    elif interval in ("15m", "15min", "15minute"):
        date_range_days = max(lookback // 25 + 1, 7)
    else:
        date_range_days = max(lookback * 2, lookback + 10)

    try:
        end = date.today()
        start = end - timedelta(days=date_range_days)
        frame = get_candle_provider().get_candles(symbol, interval, start, end)
    except Exception as error:
        LOGGER.warning("Candles fetch for %s failed: %s", symbol, error)
        raise HTTPException(status_code=502, detail=str(error)) from error

    if frame.empty:
        candles: list[dict[str, Any]] = []
    else:
        tail = frame.tail(lookback)
        candles = [
            {
                "t": row["timestamp"].isoformat() if hasattr(row["timestamp"], "isoformat") else str(row["timestamp"]),
                "o": float(row["open"]),
                "h": float(row["high"]),
                "l": float(row["low"]),
                "c": float(row["close"]),
                "v": float(row["volume"] or 0),
            }
            for row in tail.to_dict(orient="records")
        ]
    payload = {"symbol": symbol, "interval": interval, "candles": candles}
    _candles_cache[key] = (time.monotonic() + _CANDLES_TTL_SECONDS, payload)
    return payload


@router.post("/stock/{symbol}/tools/{tool_name}/refresh", response_model=ToolCacheEntry)
def refresh_stock_tool(
    symbol: str,
    tool_name: str,
    request: Request,
    confirmed: bool = Query(False),
) -> ToolCacheEntry:
    if tool_name not in _TRACKED_TOOLS:
        raise HTTPException(status_code=404, detail=f"Unknown tool {tool_name!r}")
    entry = _invoke_tool(tool_name, symbol, confirmed=confirmed)
    bus = getattr(getattr(request.app, "state", None), "event_bus", None)
    if bus is not None and hasattr(bus, "broadcast_tool_cache"):
        try:
            bus.broadcast_tool_cache(symbol.upper(), tool_name)
        except Exception:
            pass
    return ToolCacheEntry(**entry)
