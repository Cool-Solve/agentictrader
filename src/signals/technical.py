from __future__ import annotations

import argparse
from datetime import UTC, date, datetime, timedelta
import math

import httpx
import pandas as pd

from src.data.upstox_client import UpstoxClient

from .base import TechnicalView

REQUIRED_COLUMNS = {"timestamp", "open", "high", "low", "close", "volume"}


def _ensure_candles(candles: pd.DataFrame) -> pd.DataFrame:
    missing = REQUIRED_COLUMNS - set(candles.columns)
    if missing:
        raise ValueError(f"Candles are missing required columns: {sorted(missing)}")
    frame = candles.copy()
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True)
    for column in ["open", "high", "low", "close", "volume"]:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame = frame.dropna(subset=["timestamp", "open", "high", "low", "close"]).sort_values("timestamp").reset_index(drop=True)
    if frame.empty:
        raise ValueError("At least one candle is required.")
    return frame


def _ema(series: pd.Series, span: int) -> pd.Series:
    return series.ewm(span=span, adjust=False).mean()


def _rsi(series: pd.Series, period: int = 14) -> pd.Series:
    delta = series.diff()
    gains = delta.clip(lower=0)
    losses = -delta.clip(upper=0)
    avg_gain = gains.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    avg_loss = losses.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    relative_strength = avg_gain / avg_loss.replace(0, pd.NA)
    rsi = 100 - (100 / (1 + relative_strength))
    return rsi.fillna(100.0)


def _atr(frame: pd.DataFrame, period: int = 14) -> pd.Series:
    previous_close = frame["close"].shift(1)
    true_range = pd.concat(
        [
            frame["high"] - frame["low"],
            (frame["high"] - previous_close).abs(),
            (frame["low"] - previous_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return true_range.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()


def _infer_bar_minutes(frame: pd.DataFrame) -> int:
    deltas = frame["timestamp"].diff().dropna().dt.total_seconds().div(60)
    if deltas.empty:
        return 1
    return max(1, int(round(float(deltas.median()))))


def compute_indicator_frame(candles: pd.DataFrame) -> pd.DataFrame:
    frame = _ensure_candles(candles)
    typical_price = (frame["high"] + frame["low"] + frame["close"]) / 3
    cumulative_volume = frame["volume"].replace(0, pd.NA).cumsum()

    frame["ema_9"] = _ema(frame["close"], 9)
    frame["ema_21"] = _ema(frame["close"], 21)
    frame["ema_50"] = _ema(frame["close"], 50)
    frame["rsi_14"] = _rsi(frame["close"], 14)
    frame["macd"] = _ema(frame["close"], 12) - _ema(frame["close"], 26)
    frame["macd_signal"] = _ema(frame["macd"], 9)
    frame["macd_diff"] = frame["macd"] - frame["macd_signal"]
    frame["atr_14"] = _atr(frame, 14)
    frame["vwap"] = (typical_price * frame["volume"]).cumsum() / cumulative_volume

    diff_sign = frame["macd_diff"].apply(lambda value: 1 if value > 0 else (-1 if value < 0 else 0))
    previous_sign = diff_sign.shift(1).fillna(0)
    frame["macd_cross"] = pd.Series(pd.NA, index=frame.index, dtype="object")
    frame.loc[(diff_sign > 0) & (previous_sign <= 0), "macd_cross"] = "bull_cross"
    frame.loc[(diff_sign < 0) & (previous_sign >= 0), "macd_cross"] = "bear_cross"
    return frame


def _score_components(latest: pd.Series) -> float:
    score = 0.0
    if latest["macd_diff"] > 0:
        score += 0.4
    elif latest["macd_diff"] < 0:
        score -= 0.4

    if latest["rsi_14"] < 30:
        score += 0.2
    elif latest["rsi_14"] > 70:
        score -= 0.2

    close = float(latest["close"])
    vwap = float(latest["vwap"]) if not pd.isna(latest["vwap"]) else close
    if vwap > 0:
        delta_pct = abs(close - vwap) / vwap
        if delta_pct <= 0.001:
            pass
        elif close > vwap:
            score += 0.2
        else:
            score -= 0.2

    if latest["ema_9"] > latest["ema_21"] > latest["ema_50"]:
        score += 0.2
    elif latest["ema_9"] < latest["ema_21"] < latest["ema_50"]:
        score -= 0.2

    return max(-1.0, min(1.0, round(score, 6)))


def score(symbol: str, candles: pd.DataFrame) -> TechnicalView:
    """Score a candle window using a deterministic blend of MACD, RSI, VWAP, and EMA stack."""

    frame = compute_indicator_frame(candles)
    latest = frame.iloc[-1]
    recent_window = frame.tail(20)
    cross_rows = frame[frame["macd_cross"].notna()]
    latest_cross = cross_rows.iloc[-1] if not cross_rows.empty else None

    if latest_cross is not None:
        macd_state = str(latest_cross["macd_cross"])
        cross_age_min = int(
            round((latest["timestamp"] - latest_cross["timestamp"]).total_seconds() / 60)
        )
    else:
        macd_state = "neutral"
        cross_age_min = None

    close = float(latest["close"])
    vwap = float(latest["vwap"]) if not pd.isna(latest["vwap"]) else close
    if vwap > 0 and abs(close - vwap) / vwap <= 0.001:
        vwap_status = "at"
    elif close > vwap:
        vwap_status = "above"
    else:
        vwap_status = "below"

    if latest["ema_9"] > latest["ema_21"] > latest["ema_50"]:
        ema_stack = "bullish"
    elif latest["ema_9"] < latest["ema_21"] < latest["ema_50"]:
        ema_stack = "bearish"
    else:
        ema_stack = "mixed"

    generated_at = latest["timestamp"].to_pydatetime().astimezone(UTC)
    return TechnicalView(
        symbol=symbol.upper(),
        generated_at=generated_at,
        rsi_14=round(float(latest["rsi_14"]), 6),
        macd_state=macd_state,
        macd_cross_age_min=cross_age_min,
        vwap_status=vwap_status,
        ema_stack=ema_stack,
        atr_14=round(float(latest["atr_14"]), 6),
        support=round(float(recent_window["low"].min()), 6),
        resistance=round(float(recent_window["high"].max()), 6),
        score=_score_components(latest),
    )


def _load_live_candles(symbol: str, interval: str, lookback_days: int) -> pd.DataFrame:
    client = UpstoxClient()
    try:
        to_ts = date.today()
        from_ts = to_ts - timedelta(days=lookback_days)
        try:
            return client.get_candles(symbol, interval, from_ts, to_ts)
        except httpx.HTTPStatusError as error:
            if error.response.status_code != 400:
                raise
            to_ts = date.today() - timedelta(days=1)
            from_ts = to_ts - timedelta(days=lookback_days)
            try:
                return client.get_candles(symbol, interval, from_ts, to_ts)
            except httpx.HTTPStatusError:
                return client.get_candles(symbol, "1d", to_ts - timedelta(days=max(lookback_days, 120)), to_ts)
    finally:
        client.close()


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Compute technical signal view for a symbol.")
    parser.add_argument("--symbol", required=True, help="Ticker symbol or Upstox instrument key.")
    parser.add_argument("--interval", default="1d", help="Candle interval to request.")
    parser.add_argument("--lookback-days", type=int, default=120, help="How many days of candles to fetch.")
    return parser.parse_args()


def _main() -> None:
    args = _parse_args()
    candles = _load_live_candles(args.symbol, args.interval, args.lookback_days)
    view = score(args.symbol, candles)
    print(view.model_dump_json(indent=2))


if __name__ == "__main__":
    _main()
