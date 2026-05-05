from __future__ import annotations

import logging
from datetime import date, datetime

import pandas as pd

from src.data.providers.base import (
    CandleProvider,
    ProviderUnavailable,
)
from src.data.upstox_client import UpstoxClient

LOGGER = logging.getLogger(__name__)


class UpstoxRestCandleProvider(CandleProvider):
    """Last-resort candle provider hitting Upstox REST.

    Kept for continuity so that intervals / history windows not supported by yfinance
    (or when yfinance is down) still work. Not used for live LTP polling anymore.
    """

    name = "upstox_rest"

    def get_candles(
        self,
        symbol: str,
        interval: str,
        from_ts: datetime | date,
        to_ts: datetime | date,
    ) -> pd.DataFrame:
        client = UpstoxClient()
        try:
            try:
                return client.get_candles(symbol, interval, from_ts, to_ts)
            except Exception as error:
                raise ProviderUnavailable(f"Upstox REST candles failed for {symbol}: {error}") from error
        finally:
            try:
                client.close()
            except Exception:
                pass
