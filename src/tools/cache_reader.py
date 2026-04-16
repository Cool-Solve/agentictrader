from __future__ import annotations

from datetime import UTC, datetime
import json
from pathlib import Path
from typing import Any

from src.config import settings

TOOL_TTLS: dict[str, int] = {
    "options_chain": 180,
    "put_call_ratio": 180,
    "delivery_percentage": 86400,
    "fii_dii_flows": 86400,
    "india_vix": 60,
    "corporate_actions": 3600,
    "sector_heatmap": 60,
    "bulk_block_deals": 86400,
    "fundamentals": 3600,
    "chart_vision": 90,
    "web_search": 1800,
    "quick_backtest": 3600,
    "correlation_check": 3600,
    "position_heat": 900,
}

_TOOL_PREFIX: dict[str, str] = {
    "fii_dii_flows": "",
    "india_vix": "",
    "corporate_actions": "CORPORATE_ACTIONS",
    "sector_heatmap": "SECTOR_HEATMAP",
    "bulk_block_deals": "BULK_BLOCK_DEALS",
}


def _parse_iso(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def _latest_file(paths: list[Path]) -> Path | None:
    if not paths:
        return None
    return max(paths, key=lambda p: p.stat().st_mtime)


def _entry(
    *,
    tool: str,
    payload: Any,
    cached_at: datetime | None,
    source: str,
) -> dict[str, Any]:
    ttl = TOOL_TTLS.get(tool)
    stale = True
    if cached_at is not None and ttl is not None:
        stale = (datetime.now(UTC) - cached_at).total_seconds() > ttl
    return {
        "tool": tool,
        "payload": payload,
        "cached_at": cached_at.isoformat() if cached_at else None,
        "ttl_seconds": ttl,
        "stale": stale,
        "source": source,
    }


def _missing(tool: str) -> dict[str, Any]:
    return {
        "tool": tool,
        "payload": None,
        "cached_at": None,
        "ttl_seconds": TOOL_TTLS.get(tool),
        "stale": True,
        "source": "none",
    }


def _read_nse(tool: str, symbol: str) -> dict[str, Any]:
    nse_dir = settings.cache_dir_path / "nse"
    if not nse_dir.exists():
        return _missing(tool)
    prefix = _TOOL_PREFIX.get(tool, symbol.upper())
    pattern = f"{prefix}_{tool}_*.json" if prefix else f"*_{tool}_*.json"
    matches = list(nse_dir.glob(pattern))
    latest = _latest_file(matches)
    if latest is None:
        return _missing(tool)
    try:
        blob = json.loads(latest.read_text())
    except (json.JSONDecodeError, OSError):
        return _missing(tool)
    cached_at = _parse_iso(blob.get("cached_at"))
    value = blob.get("value")
    if isinstance(value, dict) and "value" in value:
        payload = value["value"]
    else:
        payload = value
    return _entry(tool=tool, payload=payload, cached_at=cached_at, source="nse_cache")


def _read_fundamentals(symbol: str) -> dict[str, Any]:
    path = settings.cache_dir_path / "fundamentals" / f"{symbol.upper()}.json"
    if not path.exists():
        return _missing("fundamentals")
    try:
        blob = json.loads(path.read_text())
    except (json.JSONDecodeError, OSError):
        return _missing("fundamentals")
    cached_at = _parse_iso(blob.get("generated_at"))
    return _entry(tool="fundamentals", payload=blob, cached_at=cached_at, source="fundamentals_cache")


def _read_vision(symbol: str) -> dict[str, Any]:
    vision_dir = settings.cache_dir_path / "vision"
    if not vision_dir.exists():
        return _missing("chart_vision")
    candidates: list[tuple[Path, dict[str, Any]]] = []
    symbol_upper = symbol.upper()
    for path in vision_dir.glob("*.json"):
        try:
            blob = json.loads(path.read_text())
        except (json.JSONDecodeError, OSError):
            continue
        value = blob.get("value") or {}
        evidence = value.get("evidence") if isinstance(value, dict) else None
        if isinstance(evidence, list) and any(symbol_upper in str(e).upper() for e in evidence):
            candidates.append((path, blob))
    if not candidates:
        return _missing("chart_vision")
    path, blob = max(candidates, key=lambda pair: pair[0].stat().st_mtime)
    cached_at = _parse_iso(blob.get("cached_at"))
    value = blob.get("value") or {}
    payload = value.get("value") if isinstance(value, dict) else value
    return _entry(tool="chart_vision", payload=payload, cached_at=cached_at, source="vision_cache")


def _read_from_tool_calls(
    tool: str,
    symbol: str,
    tool_calls: list[dict[str, Any]] | None,
) -> dict[str, Any] | None:
    if not tool_calls:
        return None
    symbol_upper = symbol.upper()
    candidates = [tc for tc in tool_calls if tc.get("name") == tool]
    if tool == "web_search":
        candidates = [
            tc for tc in candidates
            if symbol_upper in json.dumps(tc.get("inputs", {}), default=str).upper()
        ]
    if not candidates:
        return None
    latest = max(candidates, key=lambda tc: str(tc.get("called_at") or ""))
    outputs = latest.get("outputs") or {}
    payload = outputs.get("value")
    cached_at = _parse_iso(latest.get("called_at") or outputs.get("timestamp"))
    return _entry(tool=tool, payload=payload, cached_at=cached_at, source="debate_tool_call")


def read_cached(
    tool: str,
    symbol: str,
    *,
    tool_calls: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Return a ToolCacheEntry-shaped dict for the given tool + symbol.

    Cache sources, in order:
    1. Tool-specific disk cache (nse/, vision/, fundamentals/).
    2. The most recent debate's tool_calls (for web_search, chart_vision fallback).
    3. A `missing` sentinel entry.
    """
    tool = tool.strip()
    if tool in {
        "options_chain",
        "put_call_ratio",
        "delivery_percentage",
        "fii_dii_flows",
        "india_vix",
        "corporate_actions",
        "sector_heatmap",
        "bulk_block_deals",
    }:
        entry = _read_nse(tool, symbol)
        if tool == "put_call_ratio" and entry["payload"] is None:
            oc_entry = _read_nse("options_chain", symbol)
            oc_payload = oc_entry.get("payload")
            if isinstance(oc_payload, dict) and oc_payload.get("put_call_ratio") is not None:
                return _entry(
                    tool="put_call_ratio",
                    payload={"symbol": symbol.upper(), "put_call_ratio": oc_payload["put_call_ratio"]},
                    cached_at=_parse_iso(oc_entry.get("cached_at")),
                    source="nse_cache",
                )
    elif tool == "fundamentals":
        entry = _read_fundamentals(symbol)
    elif tool == "chart_vision":
        entry = _read_vision(symbol)
    else:
        entry = _missing(tool)

    if entry["payload"] is None:
        fallback = _read_from_tool_calls(tool, symbol, tool_calls)
        if fallback is not None:
            return fallback
    return entry
