from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pandas as pd

from src.data.upstox_client import UpstoxClient

from .base import ToolRegistry, ToolResult


def _load_candles(symbol: str, lookback_days: int) -> pd.DataFrame:
    client = UpstoxClient()
    try:
        end = date.today()
        start = end - timedelta(days=lookback_days)
        return client.get_candles(symbol, "1d", start, end)
    finally:
        client.close()


def _manual_backtest(candles: pd.DataFrame, params: dict[str, Any]) -> dict[str, float]:
    frame = candles.copy()
    close = frame["close"].astype(float)
    fast_span = int(params.get("fast_ema", 9))
    slow_span = int(params.get("slow_ema", 21))
    frame["fast"] = close.ewm(span=fast_span, adjust=False).mean()
    frame["slow"] = close.ewm(span=slow_span, adjust=False).mean()
    frame["signal"] = (frame["fast"] > frame["slow"]).astype(int)
    frame["entry"] = frame["signal"].diff() == 1
    frame["exit"] = frame["signal"].diff() == -1

    entries = frame.index[frame["entry"]].tolist()
    exits = frame.index[frame["exit"]].tolist()
    trades: list[float] = []
    for entry in entries:
        exit_candidates = [exit_index for exit_index in exits if exit_index > entry]
        exit_index = exit_candidates[0] if exit_candidates else frame.index[-1]
        entry_price = float(frame.loc[entry, "close"])
        exit_price = float(frame.loc[exit_index, "close"])
        trades.append((exit_price - entry_price) / entry_price)

    if not trades:
        return {"expectancy": 0.0, "win_rate": 0.0, "max_dd": 0.0, "n_trades": 0.0}

    expectancy = sum(trades) / len(trades)
    win_rate = sum(1 for trade in trades if trade > 0) / len(trades)
    cumulative = pd.Series(trades).cumsum()
    drawdown = (cumulative.cummax() - cumulative).max()
    return {
        "expectancy": round(float(expectancy), 6),
        "win_rate": round(float(win_rate), 6),
        "max_dd": round(float(drawdown), 6),
        "n_trades": float(len(trades)),
    }


def quick_backtest(
    params: dict[str, Any],
    symbol: str,
    lookback_days: int = 90,
    *,
    candles: pd.DataFrame | None = None,
) -> ToolResult:
    candle_frame = candles if candles is not None else _load_candles(symbol, lookback_days)
    metrics = _manual_backtest(candle_frame, params)
    return ToolResult(
        name="quick_backtest",
        value=metrics,
        evidence=[f"EMA crossover backtest on {len(candle_frame)} candles for {symbol}"],
        timestamp=datetime.now(UTC),
        fresh_for_seconds=300,
        provider="vectorbt-thin",
    )


def register_tools(registry: ToolRegistry) -> None:
    registry.register("quick_backtest", quick_backtest, {"backtest", "intelligence"})
