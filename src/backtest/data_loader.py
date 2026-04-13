from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

import httpx
import pandas as pd

from src.config import settings
from src.data.upstox_client import UpstoxClient

REQUIRED_COLUMNS = ["timestamp", "open", "high", "low", "close", "volume", "open_interest"]


def _coerce_date(value: date | datetime) -> date:
    if isinstance(value, datetime):
        return value.date()
    return value


def _safe_symbol(symbol: str) -> str:
    return symbol.upper().replace("|", "_").replace("/", "_")


def _cache_root(data_dir: str | Path | None = None) -> Path:
    if data_dir is not None:
        return Path(data_dir)
    return settings.data_dir_path


def cache_path(
    symbol: str,
    start: date | datetime,
    end: date | datetime,
    interval: str,
    *,
    data_dir: str | Path | None = None,
) -> Path:
    root = _cache_root(data_dir)
    return (
        root
        / "hist"
        / f"{_safe_symbol(symbol)}_{interval}_{_coerce_date(start).isoformat()}_{_coerce_date(end).isoformat()}.csv"
    )


def _normalize_frame(frame: pd.DataFrame) -> pd.DataFrame:
    normalized = frame.copy()
    for column in REQUIRED_COLUMNS:
        if column not in normalized.columns:
            normalized[column] = pd.NA
    normalized["timestamp"] = pd.to_datetime(normalized["timestamp"], utc=True)
    for column in REQUIRED_COLUMNS[1:]:
        normalized[column] = pd.to_numeric(normalized[column], errors="coerce")
    normalized = normalized.dropna(subset=["timestamp", "open", "high", "low", "close"])
    return normalized.sort_values("timestamp").reset_index(drop=True)


def _read_cache(path: Path) -> pd.DataFrame:
    return _normalize_frame(pd.read_csv(path))


def _write_cache(path: Path, frame: pd.DataFrame) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False)


def _fetch_from_upstox(
    symbol: str,
    interval: str,
    start_date: date,
    end_date: date,
) -> pd.DataFrame:
    client = UpstoxClient()
    try:
        try:
            frame = client.get_candles(symbol, interval, start_date, end_date)
        except httpx.HTTPStatusError as error:
            if error.response.status_code != 400:
                raise
            fallback_end = min(end_date, date.today() - timedelta(days=1))
            if fallback_end < start_date:
                raise
            frame = client.get_candles(symbol, interval, start_date, fallback_end)
    finally:
        client.close()
    return _normalize_frame(frame)


def lookback_window(lookback_days: int, *, end: date | None = None) -> tuple[date, date]:
    end_date = end or date.today()
    return end_date - timedelta(days=lookback_days), end_date


def load_candles(
    symbol: str,
    start: date | datetime,
    end: date | datetime,
    interval: str = "1d",
    *,
    force_refresh: bool = False,
    data_dir: str | Path | None = None,
) -> pd.DataFrame:
    start_date = _coerce_date(start)
    end_date = _coerce_date(end)
    if end_date < start_date:
        raise ValueError(f"End date {end_date.isoformat()} is earlier than start date {start_date.isoformat()}.")

    path = cache_path(symbol, start_date, end_date, interval, data_dir=data_dir)
    if path.exists() and not force_refresh:
        cached = _read_cache(path)
        if not cached.empty:
            return cached

    frame = _fetch_from_upstox(symbol, interval, start_date, end_date)
    if frame.empty:
        raise RuntimeError(
            f"Upstox returned no candles for {symbol.upper()} interval={interval} "
            f"between {start_date.isoformat()} and {end_date.isoformat()}."
        )

    _write_cache(path, frame)
    return frame
