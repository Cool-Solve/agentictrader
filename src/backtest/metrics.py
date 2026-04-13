from __future__ import annotations

from collections.abc import Sequence
import math

import pandas as pd

SUMMARY_COLUMNS = {
    "expectancy",
    "final_equity",
    "max_drawdown",
    "sharpe",
    "time_under_water",
    "total_return",
    "trade_count",
    "win_rate",
}


def build_equity_curve(trade_returns: Sequence[float], *, start_equity: float = 100_000.0) -> pd.Series:
    equity = [float(start_equity)]
    current = float(start_equity)
    for trade_return in trade_returns:
        current *= 1 + float(trade_return)
        equity.append(round(current, 6))
    return pd.Series(equity, dtype="float64")


def max_drawdown(equity_curve: pd.Series) -> float:
    if equity_curve.empty:
        return 0.0
    running_peak = equity_curve.cummax()
    drawdown = (running_peak - equity_curve) / running_peak.replace(0, pd.NA)
    return round(float(drawdown.fillna(0.0).max()), 6)


def sharpe_ratio(trade_returns: Sequence[float]) -> float:
    if len(trade_returns) < 2:
        return 0.0
    series = pd.Series([float(value) for value in trade_returns], dtype="float64")
    std = float(series.std(ddof=1))
    if std == 0.0:
        return 0.0
    return round(float((series.mean() / std) * math.sqrt(len(series))), 6)


def time_under_water(equity_curve: pd.Series) -> float:
    if equity_curve.empty:
        return 0.0
    running_peak = equity_curve.cummax()
    underwater = (equity_curve < running_peak).sum()
    return round(float(underwater / len(equity_curve)), 6)


def summarize_trade_returns(
    trade_returns: Sequence[float],
    *,
    start_equity: float = 100_000.0,
    equity_curve: pd.Series | None = None,
) -> dict[str, float]:
    normalized_returns = [float(value) for value in trade_returns]
    curve = equity_curve if equity_curve is not None else build_equity_curve(normalized_returns, start_equity=start_equity)
    if curve.empty:
        curve = pd.Series([float(start_equity)], dtype="float64")

    if normalized_returns:
        expectancy = sum(normalized_returns) / len(normalized_returns)
        win_rate = sum(1 for value in normalized_returns if value > 0.0) / len(normalized_returns)
    else:
        expectancy = 0.0
        win_rate = 0.0

    initial_equity = float(curve.iloc[0]) if len(curve) else float(start_equity)
    final_equity = float(curve.iloc[-1]) if len(curve) else float(start_equity)
    total_return = ((final_equity - initial_equity) / initial_equity) if initial_equity else 0.0
    return {
        "trade_count": float(len(normalized_returns)),
        "expectancy": round(float(expectancy), 6),
        "win_rate": round(float(win_rate), 6),
        "total_return": round(float(total_return), 6),
        "final_equity": round(final_equity, 6),
        "max_drawdown": max_drawdown(curve),
        "sharpe": sharpe_ratio(normalized_returns),
        "time_under_water": time_under_water(curve),
    }
