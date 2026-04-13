from __future__ import annotations

import argparse
from collections.abc import Iterable
import itertools
from pathlib import Path
from typing import Any

import pandas as pd
import vectorbt as vbt

from src.signals.technical import _atr, _ema, _ensure_candles, _rsi

from .data_loader import load_candles, lookback_window
from .metrics import summarize_trade_returns

DEFAULT_PARAM_GRID: dict[str, list[float | int]] = {
    "rsi_entry_max": [35, 40],
    "rsi_exit_min": [60, 65],
    "macd_fast": [8, 12],
    "macd_slow": [21, 26],
    "macd_signal": [5, 9],
    "atr_stop_mult": [1.5, 2.0],
    "atr_target_mult": [2.0, 3.0],
}


def _iter_param_grid(param_grid: dict[str, Iterable[float | int]]) -> list[dict[str, float | int]]:
    keys = list(param_grid)
    values = [list(param_grid[key]) for key in keys]
    return [dict(zip(keys, combo, strict=False)) for combo in itertools.product(*values)]


def _indicator_frame(candles: pd.DataFrame, params: dict[str, float | int]) -> pd.DataFrame:
    frame = _ensure_candles(candles)
    close = frame["close"].astype("float64")
    macd_fast = int(params["macd_fast"])
    macd_slow = int(params["macd_slow"])
    macd_signal = int(params["macd_signal"])

    frame["rsi_14"] = _rsi(close, 14)
    frame["atr_14"] = _atr(frame, 14)
    frame["macd_line"] = _ema(close, macd_fast) - _ema(close, macd_slow)
    frame["macd_signal_line"] = _ema(frame["macd_line"], macd_signal)
    frame["macd_cross_up"] = (frame["macd_line"] > frame["macd_signal_line"]) & (
        frame["macd_line"].shift(1) <= frame["macd_signal_line"].shift(1)
    )
    frame["macd_cross_down"] = (frame["macd_line"] < frame["macd_signal_line"]) & (
        frame["macd_line"].shift(1) >= frame["macd_signal_line"].shift(1)
    )
    return frame


def _simulate_strategy(
    candles: pd.DataFrame,
    params: dict[str, float | int],
    *,
    start_equity: float = 100_000.0,
) -> dict[str, float]:
    frame = _indicator_frame(candles, params)
    trade_returns: list[float] = []
    equity_points = [float(start_equity)]
    in_position = False
    entry_price = 0.0
    stop_price = 0.0
    target_price = 0.0
    current_equity = float(start_equity)

    for index in range(1, len(frame)):
        row = frame.iloc[index]
        if not in_position:
            if bool(row["macd_cross_up"]) and float(row["rsi_14"]) <= float(params["rsi_entry_max"]) and pd.notna(row["atr_14"]):
                entry_price = float(row["close"])
                atr_value = float(row["atr_14"])
                stop_price = entry_price - (float(params["atr_stop_mult"]) * atr_value)
                target_price = entry_price + (float(params["atr_target_mult"]) * atr_value)
                in_position = True
            continue

        exit_price: float | None = None
        if float(row["low"]) <= stop_price:
            exit_price = stop_price
        elif float(row["high"]) >= target_price:
            exit_price = target_price
        elif bool(row["macd_cross_down"]) or float(row["rsi_14"]) >= float(params["rsi_exit_min"]):
            exit_price = float(row["close"])

        if exit_price is None:
            continue

        trade_return = (exit_price - entry_price) / entry_price if entry_price else 0.0
        trade_returns.append(round(float(trade_return), 6))
        current_equity *= 1 + trade_return
        equity_points.append(round(current_equity, 6))
        in_position = False

    if in_position and entry_price:
        final_close = float(frame.iloc[-1]["close"])
        trade_return = (final_close - entry_price) / entry_price
        trade_returns.append(round(float(trade_return), 6))
        current_equity *= 1 + trade_return
        equity_points.append(round(current_equity, 6))

    metrics = summarize_trade_returns(
        trade_returns,
        start_equity=start_equity,
        equity_curve=pd.Series(equity_points, dtype="float64"),
    )
    return metrics


def sweep(
    symbol: str,
    param_grid: dict[str, Iterable[float | int]] | None = None,
    *,
    lookback_days: int = 180,
    interval: str = "1d",
    force_refresh: bool = False,
    data_dir: str | Path | None = None,
) -> pd.DataFrame:
    start_date, end_date = lookback_window(lookback_days)
    candles = load_candles(
        symbol,
        start_date,
        end_date,
        interval,
        force_refresh=force_refresh,
        data_dir=data_dir,
    )
    grid = _iter_param_grid(param_grid or DEFAULT_PARAM_GRID)
    rows: list[dict[str, Any]] = []
    for params in grid:
        metrics = _simulate_strategy(candles, params)
        row = {
            **params,
            **metrics,
            "symbol": symbol.upper(),
            "interval": interval,
            "candles_count": int(len(candles)),
            "source": "upstox",
            "force_refresh": bool(force_refresh),
            "vectorbt_version": getattr(vbt, "__version__", "unknown"),
        }
        rows.append(row)

    frame = pd.DataFrame(rows)
    if frame.empty:
        return frame
    return frame.sort_values(
        by=["sharpe", "expectancy", "total_return", "trade_count"],
        ascending=[False, False, False, False],
    ).reset_index(drop=True)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run a bounded live Upstox parameter sweep.")
    parser.add_argument("--symbol", required=True, help="Ticker symbol to sweep.")
    parser.add_argument("--lookback", type=int, default=180, help="How many days of candles to load.")
    parser.add_argument("--interval", default="1d", help="Upstox historical interval.")
    parser.add_argument("--top", type=int, default=10, help="How many top rows to print.")
    parser.add_argument("--force-refresh", action="store_true", help="Bypass the local candle cache.")
    parser.add_argument(
        "--data-dir",
        default="data/backtest",
        help="Backtest storage directory for live pulls and caches.",
    )
    return parser.parse_args()


def _main() -> None:
    args = _parse_args()
    frame = sweep(
        args.symbol,
        lookback_days=args.lookback,
        interval=args.interval,
        force_refresh=args.force_refresh,
        data_dir=args.data_dir,
    )
    if frame.empty:
        raise RuntimeError("The live parameter sweep returned no rows.")
    print(frame.head(args.top).to_string(index=False))


if __name__ == "__main__":
    _main()
