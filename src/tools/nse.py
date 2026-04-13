from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from contextlib import redirect_stdout
import hashlib
import json
import io
from typing import Any

import pandas as pd

from .base import ToolRegistry, ToolResult, read_disk_cache, write_disk_cache

_NSE_TTLS = {
    "options_chain": 180,
    "put_call_ratio": 180,
    "fii_dii_flows": 86400,
    "delivery_percentage": 86400,
    "india_vix": 60,
    "corporate_actions": 3600,
    "sector_heatmap": 60,
    "bulk_block_deals": 86400,
}


def _normalize_symbol(symbol: str) -> str:
    return symbol.split("|")[-1].upper()


def _nse_date(value: date) -> str:
    return value.strftime("%d-%m-%Y")


def _as_records(payload: Any) -> list[dict[str, Any]]:
    if payload is None:
        return []
    if isinstance(payload, pd.DataFrame):
        return payload.to_dict(orient="records")
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        return [payload]
    return []


def _extract_underlying_value(payload: Any) -> float | None:
    if isinstance(payload, dict):
        for key in ("underlyingValue", "underlying_value", "underlying"):
            if key in payload:
                try:
                    return float(payload[key])
                except (TypeError, ValueError):
                    pass
        for value in payload.values():
            extracted = _extract_underlying_value(value)
            if extracted is not None:
                return extracted
    if isinstance(payload, list):
        for item in payload:
            extracted = _extract_underlying_value(item)
            if extracted is not None:
                return extracted
    return None


def _option_oi_totals(payload: Any) -> tuple[float, float, int]:
    call_oi = 0.0
    put_oi = 0.0
    legs = 0

    def walk(node: Any) -> None:
        nonlocal call_oi, put_oi, legs
        if isinstance(node, dict):
            if "CE" in node and isinstance(node["CE"], dict):
                call_oi += float(node["CE"].get("openInterest", 0) or 0)
                legs += 1
            if "PE" in node and isinstance(node["PE"], dict):
                put_oi += float(node["PE"].get("openInterest", 0) or 0)
                legs += 1
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(payload)
    return call_oi, put_oi, legs


def _primary_options_chain(symbol: str) -> Any:
    from nselib.derivatives import nse_live_option_chain

    return nse_live_option_chain(symbol)


def _fallback_options_chain(symbol: str) -> Any:
    from jugaad_data.nse import NSELive

    return NSELive().stock_quote_fno(symbol)


def _primary_fii_dii_flows(trade_date: str) -> Any:
    from nselib.derivatives import fii_derivatives_statistics

    return fii_derivatives_statistics(trade_date)


def _fallback_fii_dii_flows(trade_date: str) -> Any:
    return {"trade_date": trade_date, "records": []}


def _primary_delivery_percentage(symbol: str, from_date: str, to_date: str) -> Any:
    from nselib.capital_market import deliverable_position_data

    return deliverable_position_data(symbol, from_date=from_date, to_date=to_date)


def _fallback_delivery_percentage(symbol: str, _: str, __: str) -> Any:
    from jugaad_data.nse import NSELive

    return NSELive().trade_info(symbol)


def _primary_india_vix(from_date: str, to_date: str) -> Any:
    from nselib.capital_market import india_vix_data

    return india_vix_data(from_date=from_date, to_date=to_date)


def _fallback_india_vix(_: str, __: str) -> Any:
    from jugaad_data.nse import NSELive

    return NSELive().live_index("INDIA VIX")


def _primary_corporate_actions(from_date: str, to_date: str) -> Any:
    from nselib.capital_market import corporate_actions_for_equity

    return corporate_actions_for_equity(from_date=from_date, to_date=to_date)


def _fallback_corporate_actions(_: str, __: str) -> Any:
    from jugaad_data.nse import NSELive

    return NSELive().corporate_announcements()


def _primary_sector_heatmap() -> Any:
    from nselib.capital_market import market_watch_all_indices

    with redirect_stdout(io.StringIO()):
        return market_watch_all_indices()


def _fallback_sector_heatmap() -> Any:
    from jugaad_data.nse import NSELive

    return NSELive().all_indices()


def _primary_bulk_block_deals(from_date: str, to_date: str) -> Any:
    from nselib.capital_market import block_deals_data, bulk_deal_data

    return {
        "block": _as_records(block_deals_data(from_date=from_date, to_date=to_date)),
        "bulk": _as_records(bulk_deal_data(from_date=from_date, to_date=to_date)),
    }


def _fallback_bulk_block_deals(_: str, __: str) -> Any:
    return {"block": [], "bulk": []}


def _with_fallback(name: str, primary: Any, fallback: Any, *args: Any) -> tuple[Any, str]:
    try:
        return primary(*args), "nselib"
    except Exception:
        return fallback(*args), "jugaad-data"


def _cached_tool_value(name: str, args: dict[str, Any], ttl: int, loader: Any) -> tuple[dict[str, Any], str]:
    key = _normalize_symbol(str(args.get("symbol", name))) + "_" + name + "_" + hashlib.sha256(
        json.dumps(args, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()
    cached = read_disk_cache("nse", key, ttl)
    if cached is not None:
        return cached, str(cached.get("provider") or "cache")
    value, provider = loader()
    payload = {"provider": provider, "value": value}
    write_disk_cache("nse", key, payload)
    return payload, provider


def options_chain(symbol: str) -> ToolResult:
    symbol = _normalize_symbol(symbol)
    cached, provider = _cached_tool_value(
        "options_chain",
        {"symbol": symbol},
        _NSE_TTLS["options_chain"],
        lambda: _with_fallback("options_chain", _primary_options_chain, _fallback_options_chain, symbol),
    )
    raw = cached["value"]
    call_oi, put_oi, legs = _option_oi_totals(raw)
    pcr = round(put_oi / call_oi, 6) if call_oi else 0.0
    normalized = {
        "symbol": symbol,
        "underlying_value": _extract_underlying_value(raw),
        "total_call_oi": call_oi,
        "total_put_oi": put_oi,
        "put_call_ratio": pcr,
        "legs": legs,
        "raw": raw,
    }
    return ToolResult(
        name="options_chain",
        value=normalized,
        evidence=[f"NSE options chain for {symbol} via {provider}"],
        timestamp=datetime.now(UTC),
        fresh_for_seconds=_NSE_TTLS["options_chain"],
        provider=provider,
    )


def put_call_ratio(symbol: str) -> ToolResult:
    chain = options_chain(symbol)
    value = float(chain.value.get("put_call_ratio", 0.0))
    return ToolResult(
        name="put_call_ratio",
        value={"symbol": _normalize_symbol(symbol), "put_call_ratio": value},
        evidence=chain.evidence,
        timestamp=datetime.now(UTC),
        fresh_for_seconds=_NSE_TTLS["put_call_ratio"],
        provider=chain.provider,
    )


def fii_dii_flows(as_of: date | None = None) -> ToolResult:
    as_of = as_of or date.today()
    trade_date = _nse_date(as_of)
    cached, provider = _cached_tool_value(
        "fii_dii_flows",
        {"trade_date": trade_date},
        _NSE_TTLS["fii_dii_flows"],
        lambda: _with_fallback("fii_dii_flows", _primary_fii_dii_flows, _fallback_fii_dii_flows, trade_date),
    )
    records = _as_records(cached["value"])
    return ToolResult(
        name="fii_dii_flows",
        value={"trade_date": trade_date, "records": records, "raw": cached["value"]},
        evidence=[f"FII/DII flow snapshot for {trade_date} via {provider}"],
        timestamp=datetime.now(UTC),
        fresh_for_seconds=_NSE_TTLS["fii_dii_flows"],
        provider=provider,
    )


def delivery_percentage(symbol: str) -> ToolResult:
    symbol = _normalize_symbol(symbol)
    to_date = _nse_date(date.today())
    from_date = _nse_date(date.today() - timedelta(days=7))
    cached, provider = _cached_tool_value(
        "delivery_percentage",
        {"symbol": symbol, "from_date": from_date, "to_date": to_date},
        _NSE_TTLS["delivery_percentage"],
        lambda: _with_fallback(
            "delivery_percentage",
            _primary_delivery_percentage,
            _fallback_delivery_percentage,
            symbol,
            from_date,
            to_date,
        ),
    )
    records = _as_records(cached["value"])
    latest = records[-1] if records else {}
    value = float(latest.get("Deliverable Volume") or latest.get("deliverableVolume") or 0.0)
    traded = float(latest.get("Traded Volume") or latest.get("tradedQuantity") or 0.0)
    percentage = round((value / traded) * 100, 6) if traded else 0.0
    return ToolResult(
        name="delivery_percentage",
        value={"symbol": symbol, "delivery_percentage": percentage, "latest": latest},
        evidence=[f"Delivery data for {symbol} via {provider}"],
        timestamp=datetime.now(UTC),
        fresh_for_seconds=_NSE_TTLS["delivery_percentage"],
        provider=provider,
    )


def india_vix() -> ToolResult:
    to_date = _nse_date(date.today())
    from_date = _nse_date(date.today() - timedelta(days=7))
    cached, provider = _cached_tool_value(
        "india_vix",
        {"from_date": from_date, "to_date": to_date},
        _NSE_TTLS["india_vix"],
        lambda: _with_fallback("india_vix", _primary_india_vix, _fallback_india_vix, from_date, to_date),
    )
    records = _as_records(cached["value"])
    latest = records[-1] if records else {}
    raw_vix = latest.get("Close") or latest.get("lastPrice") or latest.get("last")
    try:
        vix = float(raw_vix or 0.0)
    except (TypeError, ValueError):
        vix = 0.0
    return ToolResult(
        name="india_vix",
        value={"vix": vix, "latest": latest, "records": records[-5:]},
        evidence=[f"India VIX via {provider}"],
        timestamp=datetime.now(UTC),
        fresh_for_seconds=_NSE_TTLS["india_vix"],
        provider=provider,
    )


def corporate_actions(watchlist: list[str] | None = None) -> ToolResult:
    watchlist = [_normalize_symbol(symbol) for symbol in (watchlist or [])]
    to_date = _nse_date(date.today() + timedelta(days=30))
    from_date = _nse_date(date.today())
    cached, provider = _cached_tool_value(
        "corporate_actions",
        {"from_date": from_date, "to_date": to_date, "watchlist": tuple(watchlist)},
        _NSE_TTLS["corporate_actions"],
        lambda: _with_fallback("corporate_actions", _primary_corporate_actions, _fallback_corporate_actions, from_date, to_date),
    )
    records = _as_records(cached["value"])
    if watchlist:
        records = [
            row for row in records if _normalize_symbol(str(row.get("Symbol") or row.get("symbol") or "")) in watchlist
        ]
    return ToolResult(
        name="corporate_actions",
        value={"records": records},
        evidence=[f"Corporate actions feed via {provider}"],
        timestamp=datetime.now(UTC),
        fresh_for_seconds=_NSE_TTLS["corporate_actions"],
        provider=provider,
    )


def sector_heatmap() -> ToolResult:
    cached, provider = _cached_tool_value(
        "sector_heatmap",
        {},
        _NSE_TTLS["sector_heatmap"],
        lambda: _with_fallback("sector_heatmap", _primary_sector_heatmap, _fallback_sector_heatmap),
    )
    records = _as_records(cached["value"])
    return ToolResult(
        name="sector_heatmap",
        value={"records": records},
        evidence=[f"NSE sector heatmap via {provider}"],
        timestamp=datetime.now(UTC),
        fresh_for_seconds=_NSE_TTLS["sector_heatmap"],
        provider=provider,
    )


def bulk_block_deals() -> ToolResult:
    to_date = _nse_date(date.today())
    from_date = _nse_date(date.today() - timedelta(days=7))
    cached, provider = _cached_tool_value(
        "bulk_block_deals",
        {"from_date": from_date, "to_date": to_date},
        _NSE_TTLS["bulk_block_deals"],
        lambda: _with_fallback("bulk_block_deals", _primary_bulk_block_deals, _fallback_bulk_block_deals, from_date, to_date),
    )
    return ToolResult(
        name="bulk_block_deals",
        value=cached["value"],
        evidence=[f"Bulk/block deals via {provider}"],
        timestamp=datetime.now(UTC),
        fresh_for_seconds=_NSE_TTLS["bulk_block_deals"],
        provider=provider,
    )


def register_tools(registry: ToolRegistry) -> None:
    registry.register("options_chain", options_chain, {"nse", "microstructure"})
    registry.register("put_call_ratio", put_call_ratio, {"nse", "microstructure"})
    registry.register("fii_dii_flows", fii_dii_flows, {"nse", "macro"})
    registry.register("delivery_percentage", delivery_percentage, {"nse", "microstructure"})
    registry.register("india_vix", india_vix, {"nse", "risk"})
    registry.register("corporate_actions", corporate_actions, {"nse", "macro"})
    registry.register("sector_heatmap", sector_heatmap, {"nse", "risk"})
    registry.register("bulk_block_deals", bulk_block_deals, {"nse", "microstructure"})
