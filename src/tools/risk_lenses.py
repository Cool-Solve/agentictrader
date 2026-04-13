from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pandas as pd
import yfinance as yf

from .base import ToolError, ToolRegistry, ToolResult


def _as_symbol(position: Any) -> str:
    if isinstance(position, str):
        return position
    if isinstance(position, dict):
        return str(position.get("symbol") or "")
    return str(getattr(position, "symbol", ""))


def _as_quantity(position: Any) -> float:
    if isinstance(position, dict):
        return float(position.get("quantity") or 0.0)
    return float(getattr(position, "quantity", 0.0))


def _as_price(position: Any) -> float:
    if isinstance(position, dict):
        return float(position.get("last_price") or position.get("average_price") or position.get("entry_price") or 0.0)
    return float(
        getattr(position, "last_price", None)
        or getattr(position, "average_price", None)
        or getattr(position, "entry_price", 0.0)
    )


def correlation_check(new_symbol: str, current_positions: list[Any], lookback_days: int = 30) -> ToolResult:
    symbols = [new_symbol] + [symbol for symbol in (_as_symbol(position) for position in current_positions) if symbol]
    if len(symbols) == 1:
        return ToolResult(
            name="correlation_check",
            value={"new_symbol": new_symbol, "correlations": {}, "flagged_symbols": []},
            evidence=["No existing positions to correlate against"],
            timestamp=datetime.now(UTC),
            fresh_for_seconds=300,
            provider="yfinance",
        )

    tickers = [symbol.split("|")[-1] + ".NS" for symbol in symbols]
    frame = yf.download(tickers=tickers, period=f"{lookback_days + 5}d", interval="1d", progress=False, threads=False)
    close = frame["Close"] if "Close" in frame else frame
    returns = close.pct_change().dropna()
    base_ticker = tickers[0]
    correlations: dict[str, float] = {}
    flagged: list[str] = []
    for ticker, symbol in zip(tickers[1:], symbols[1:], strict=False):
        corr = float(returns[base_ticker].corr(returns[ticker]))
        correlations[symbol] = round(corr, 6)
        if corr > 0.7:
            flagged.append(symbol)
    return ToolResult(
        name="correlation_check",
        value={"new_symbol": new_symbol, "correlations": correlations, "flagged_symbols": flagged},
        evidence=[f"Pearson correlation over daily returns for {lookback_days} days"],
        timestamp=datetime.now(UTC),
        fresh_for_seconds=300,
        provider="yfinance",
    )


def position_heat(positions: list[Any], stop_losses: dict[str, float], portfolio_equity: float) -> ToolResult:
    missing = [symbol for symbol in (_as_symbol(position) for position in positions) if symbol and symbol not in stop_losses]
    if missing:
        return ToolError(
            name="position_heat",
            value={"positions": len(positions)},
            evidence=["At least one position did not provide a stop loss"],
            timestamp=datetime.now(UTC),
            fresh_for_seconds=0,
            error=f"Missing stop losses for: {', '.join(missing)}",
            provider="local",
        )

    per_position: list[dict[str, float | str]] = []
    total_risk = 0.0
    for position in positions:
        symbol = _as_symbol(position)
        quantity = _as_quantity(position)
        reference_price = _as_price(position)
        stop_loss = float(stop_losses[symbol])
        at_risk = abs(reference_price - stop_loss) * quantity
        total_risk += at_risk
        per_position.append({"symbol": symbol, "at_risk": round(at_risk, 6)})

    risk_pct = round((total_risk / portfolio_equity) * 100 if portfolio_equity else 0.0, 6)
    return ToolResult(
        name="position_heat",
        value={"per_position": per_position, "total_at_risk": round(total_risk, 6), "portfolio_risk_pct": risk_pct},
        evidence=["Position heat computed from position prices, quantities, and explicit stop losses"],
        timestamp=datetime.now(UTC),
        fresh_for_seconds=60,
        provider="local",
    )


def register_tools(registry: ToolRegistry) -> None:
    registry.register("correlation_check", correlation_check, {"risk"})
    registry.register("position_heat", position_heat, {"risk"})
