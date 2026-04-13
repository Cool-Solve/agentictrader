from __future__ import annotations

from contextlib import closing
import json
import sqlite3
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from dashboard_v2.server.deps import get_db
from src.config import settings
from src.dashboard.queries import connect, load_watchlist
from src.dashboard.snapshot_refresh import SnapshotRefresher
from src.execution.paper import PaperBroker
from src.execution.upstox_live import UpstoxBroker

router = APIRouter()


def _overrides_path() -> Path:
    return Path(settings.DATA_DIR) / "watchlist_overrides.json"


def _load_overrides() -> dict[str, list[str]]:
    overrides_path = _overrides_path()
    if overrides_path.exists():
        try:
            data = json.loads(overrides_path.read_text())
            return {"added": data.get("added", []), "removed": data.get("removed", [])}
        except (json.JSONDecodeError, KeyError):
            pass
    return {"added": [], "removed": []}


def _save_overrides(overrides: dict[str, list[str]]) -> None:
    overrides_path = _overrides_path()
    overrides_path.parent.mkdir(parents=True, exist_ok=True)
    overrides_path.write_text(json.dumps(overrides, indent=2))


def get_effective_watchlist() -> list[str]:
    overrides = _load_overrides()
    base = settings.watchlist_symbols
    added = [s.upper() for s in overrides["added"]]
    removed = {s.upper() for s in overrides["removed"]}
    effective = [s for s in base if s not in removed]
    for s in added:
        if s not in effective:
            effective.append(s)
    return effective


class SymbolRequest(BaseModel):
    symbol: str


@router.get("/watchlist")
def get_watchlist(
    symbols: str | None = Query(None, description="Comma-separated symbols to filter"),
    conn: sqlite3.Connection = Depends(get_db),
) -> list[dict[str, Any]]:
    symbol_list = [s.strip().upper() for s in symbols.split(",") if s.strip()] if symbols else get_effective_watchlist()
    return load_watchlist(conn, symbols=symbol_list)


@router.get("/watchlist/symbols")
def get_watchlist_symbols() -> dict[str, Any]:
    return {"symbols": get_effective_watchlist(), "overrides": _load_overrides()}


@router.post("/watchlist/symbols")
def add_symbol(body: SymbolRequest) -> dict[str, Any]:
    symbol = body.symbol.strip().upper()
    if not symbol:
        return {"ok": False, "error": "Empty symbol"}
    overrides = _load_overrides()
    if symbol in overrides.get("removed", []):
        overrides["removed"].remove(symbol)
    if symbol not in settings.watchlist_symbols and symbol not in overrides.get("added", []):
        overrides.setdefault("added", []).append(symbol)
    _save_overrides(overrides)
    return {"ok": True, "watchlist": get_effective_watchlist()}


@router.delete("/watchlist/symbols/{symbol}")
def remove_symbol(symbol: str) -> dict[str, Any]:
    symbol = symbol.strip().upper()
    overrides = _load_overrides()
    if symbol in overrides.get("added", []):
        overrides["added"].remove(symbol)
    if symbol in settings.watchlist_symbols and symbol not in overrides.get("removed", []):
        overrides.setdefault("removed", []).append(symbol)
    _save_overrides(overrides)
    return {"ok": True, "watchlist": get_effective_watchlist()}


def _build_snapshot_refresher(*, symbols: list[str]) -> tuple[SnapshotRefresher, Any]:
    if settings.LIVE and settings.CANARY:
        broker: Any = UpstoxBroker(sandbox=False)
    else:
        broker = PaperBroker()
    return SnapshotRefresher(broker, watchlist=symbols), broker


def _refresh_watchlist_symbols(symbols: list[str], *, reason: str) -> dict[str, Any]:
    normalized = [symbol.strip().upper() for symbol in symbols if symbol.strip()]
    if not normalized:
        return {"requested": [], "refreshed": [], "errors": []}

    refresher, broker = _build_snapshot_refresher(symbols=normalized)
    refreshed: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    try:
        for symbol in normalized:
            try:
                row = refresher.refresh_symbol(symbol, event_type=reason, trigger_state=reason)
            except Exception as error:
                errors.append({"symbol": symbol, "error": str(error)})
                continue
            refreshed.append({"symbol": symbol, "generated_at": row["generated_at"]})
        try:
            refresher.refresh_portfolio(reason=reason)
        except Exception as error:
            errors.append({"symbol": "PORTFOLIO", "error": str(error)})
    finally:
        close = getattr(broker, "close", None)
        if callable(close):
            close()
    return {"requested": normalized, "refreshed": refreshed, "errors": errors}


def _symbols_for_scope(scope: Literal["all", "missing", "stale"]) -> list[str]:
    effective = get_effective_watchlist()
    if scope == "all":
        return effective
    with closing(connect()) as conn:
        rows = load_watchlist(conn, symbols=effective)
    if scope == "missing":
        return [str(row["symbol"]).upper() for row in rows if row.get("freshness_state") == "missing"]
    return [str(row["symbol"]).upper() for row in rows if row.get("freshness_state") != "fresh"]


@router.post("/watchlist/refresh/{symbol}")
def refresh_symbol(symbol: str) -> dict[str, Any]:
    normalized = symbol.strip().upper()
    if not normalized:
        raise HTTPException(status_code=400, detail="Symbol is required")
    result = _refresh_watchlist_symbols([normalized], reason="dashboard_refresh")
    if not result["refreshed"] and result["errors"]:
        raise HTTPException(status_code=502, detail=result["errors"][0]["error"])
    return {"ok": not result["errors"], **result}


@router.post("/watchlist/refresh")
def refresh_watchlist(scope: Literal["all", "missing", "stale"] = Query("missing")) -> dict[str, Any]:
    symbols = _symbols_for_scope(scope)
    result = _refresh_watchlist_symbols(symbols, reason=f"dashboard_refresh_{scope}")
    return {"ok": not result["errors"], "scope": scope, **result}
