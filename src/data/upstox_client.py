from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime
import gzip
import json
from pathlib import Path
import time
from typing import Any, AsyncIterator
from urllib.parse import quote

import httpx
import pandas as pd
from pydantic import BaseModel, Field

from src.config import settings
from src.data.upstox_auth import resolve_live_access_token

LOGGER = logging.getLogger(__name__)
TRANSIENT_STATUS_CODES = {429, 500, 502, 503, 504}


class UpstoxError(RuntimeError):
    """Base error for the Upstox data wrapper."""


class UpstoxAuthError(UpstoxError):
    """Raised when the configured Upstox access token is missing or expired."""


class Tick(BaseModel):
    instrument_key: str
    symbol: str
    last_price: float
    timestamp: datetime
    volume: int | None = None
    raw: dict[str, Any] = Field(default_factory=dict)


class Position(BaseModel):
    symbol: str
    quantity: int
    average_price: float | None = None
    last_price: float | None = None
    pnl: float | None = None
    raw: dict[str, Any] = Field(default_factory=dict)


class FundsSnapshot(BaseModel):
    available_cash: float
    utilized_margin: float = 0.0
    opening_balance: float | None = None
    raw: dict[str, Any] = Field(default_factory=dict)


@dataclass(frozen=True)
class CandleInterval:
    unit: str
    interval: int


INTERVALS: dict[str, CandleInterval] = {
    "1m": CandleInterval("minutes", 1),
    "1min": CandleInterval("minutes", 1),
    "1minute": CandleInterval("minutes", 1),
    "5m": CandleInterval("minutes", 5),
    "5min": CandleInterval("minutes", 5),
    "5minute": CandleInterval("minutes", 5),
    "15m": CandleInterval("minutes", 15),
    "15min": CandleInterval("minutes", 15),
    "15minute": CandleInterval("minutes", 15),
    "1d": CandleInterval("days", 1),
    "1day": CandleInterval("days", 1),
    "day": CandleInterval("days", 1),
}


class UpstoxClient:
    """Thin wrapper around the Upstox REST APIs with typed outputs."""

    base_url = "https://api.upstox.com"
    instrument_master_url = "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"

    def __init__(
        self,
        *,
        access_token: str | None = None,
        api_key: str | None = None,
        api_secret: str | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.access_token = access_token if access_token is not None else resolve_live_access_token()
        self._dynamic_access_token = access_token is None
        self.api_key = api_key if api_key is not None else settings.UPSTOX_API_KEY
        self.api_secret = api_secret if api_secret is not None else settings.UPSTOX_API_SECRET
        self._owns_http_client = http_client is None
        self._resolved_symbols: dict[str, str] = {}
        self._http_client = http_client or httpx.Client(
            base_url=self.base_url,
            headers={"Accept": "application/json"},
            timeout=20.0,
        )

    def close(self) -> None:
        if self._owns_http_client:
            self._http_client.close()

    def _current_access_token(self) -> str:
        if self._dynamic_access_token:
            self.access_token = resolve_live_access_token()
        return self.access_token

    def _reload_access_token(self) -> None:
        if self._dynamic_access_token:
            self.access_token = resolve_live_access_token()

    def _headers(self, *, require_auth: bool = True) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if require_auth:
            token = self._current_access_token()
            if not token:
                raise UpstoxAuthError("UPSTOX_ACCESS_TOKEN is not configured.")
            headers["Authorization"] = f"Bearer {token}"
        return headers

    def _should_retry(self, error: Exception) -> bool:
        if isinstance(error, httpx.HTTPStatusError):
            return error.response.status_code in TRANSIENT_STATUS_CODES
        return False

    def _raise_upstox_error(self, response: httpx.Response) -> None:
        if response.status_code in {401, 403}:
            raise UpstoxAuthError(response.text)
        response.raise_for_status()

        payload = response.json()
        if payload.get("status") == "error":
            error_code = payload.get("errors", [{}])[0].get("errorCode") or payload.get("errorCode")
            message = payload.get("errors", [{}])[0].get("message") or payload.get("message", response.text)
            if error_code in {"UDAPI100050", "UDAPI100069"}:
                raise UpstoxAuthError(message)
            raise UpstoxError(message)

    def _request(
        self,
        method: str,
        path: str,
        *,
        require_auth: bool = True,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        delay = 1.0
        last_error: Exception | None = None
        auth_reloaded = False
        for attempt in range(1, 5):
            try:
                response = self._http_client.request(
                    method,
                    path,
                    headers=self._headers(require_auth=require_auth),
                    params=params,
                )
                self._raise_upstox_error(response)
                return response.json()
            except UpstoxAuthError:
                if not require_auth or auth_reloaded or not self._dynamic_access_token:
                    raise
                self._reload_access_token()
                auth_reloaded = True
                continue
            except Exception as error:
                last_error = error
                if not self._should_retry(error) or attempt == 4:
                    raise
                LOGGER.warning("Retrying Upstox request %s %s after error: %s", method, path, error)
                time.sleep(delay)
                delay *= 2
        if last_error is not None:
            raise last_error
        raise UpstoxError(f"Upstox request {method} {path} failed without an error.")

    @staticmethod
    def _to_float_or_none(value: Any) -> float | None:
        if value is None:
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _extract_first_data_row(payload: dict[str, Any]) -> dict[str, Any]:
        data = payload.get("data", {})
        if isinstance(data, dict) and data:
            return next(iter(data.values()))
        raise UpstoxError("Upstox payload did not contain a data row.")

    def _instrument_master_cache_path(self) -> Path:
        return settings.cache_dir_path / "upstox" / "nse_eq_instruments.json"

    def _load_cached_instrument_master(self) -> dict[str, str] | None:
        path = self._instrument_master_cache_path()
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text())
        except json.JSONDecodeError:
            return None
        fetched_at = datetime.fromisoformat(str(payload.get("fetched_at", "")).replace("Z", "+00:00"))
        if (datetime.now(UTC) - fetched_at).total_seconds() > 86400:
            return None
        mapping = payload.get("mapping", {})
        if isinstance(mapping, dict):
            return {str(key).upper(): str(value) for key, value in mapping.items()}
        return None

    def _fetch_instrument_master(self) -> dict[str, str]:
        response = self._http_client.get(self.instrument_master_url)
        response.raise_for_status()
        records = json.loads(gzip.decompress(response.content).decode("utf-8"))
        mapping: dict[str, str] = {}
        for row in records:
            if (
                str(row.get("segment", "")).upper() == "NSE_EQ"
                and str(row.get("instrument_type", "")).upper() == "EQ"
                and row.get("trading_symbol")
                and row.get("instrument_key")
            ):
                mapping[str(row["trading_symbol"]).upper()] = str(row["instrument_key"])
        path = self._instrument_master_cache_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"fetched_at": datetime.now(UTC).isoformat(), "mapping": mapping}))
        return mapping

    def _resolve_instrument_key(self, symbol: str) -> str:
        if "|" in symbol:
            return symbol

        normalized = symbol.upper()
        if normalized in self._resolved_symbols:
            return self._resolved_symbols[normalized]

        configured = settings.resolve_upstox_symbol(symbol)
        if "|" in configured:
            self._resolved_symbols[normalized] = configured
            return configured

        master_mapping = self._load_cached_instrument_master()
        if master_mapping is None:
            try:
                master_mapping = self._fetch_instrument_master()
            except Exception:
                master_mapping = {}
        if normalized in master_mapping:
            self._resolved_symbols[normalized] = master_mapping[normalized]
            return master_mapping[normalized]

        try:
            payload = self._request(
                "GET",
                "/v1/instruments/search",
                require_auth=True,
                params={"query": normalized, "exchange": "NSE", "segment": "EQ"},
            )
        except Exception:
            return configured

        for row in payload.get("data", []):
            trading_symbol = str(row.get("trading_symbol") or "").upper()
            instrument_key = str(row.get("instrument_key") or "")
            instrument_type = str(row.get("instrument_type") or "").upper()
            if trading_symbol == normalized and instrument_key and instrument_type in {"EQ", ""}:
                self._resolved_symbols[normalized] = instrument_key
                return instrument_key

        return configured

    def resolve_instrument_token(self, symbol: str) -> str:
        return self._resolve_instrument_key(symbol)

    def get_candles(
        self,
        symbol: str,
        interval: str,
        from_ts: datetime | date,
        to_ts: datetime | date,
    ) -> pd.DataFrame:
        interval_config = INTERVALS.get(interval.lower())
        if interval_config is None:
            raise ValueError(f"Unsupported interval {interval!r}.")

        instrument_key = quote(self._resolve_instrument_key(symbol), safe="")
        from_date = (from_ts.date() if isinstance(from_ts, datetime) else from_ts).isoformat()
        to_date = (to_ts.date() if isinstance(to_ts, datetime) else to_ts).isoformat()
        path = (
            f"/v3/historical-candle/{instrument_key}/"
            f"{interval_config.unit}/{interval_config.interval}/{to_date}/{from_date}"
        )
        payload = self._request("GET", path, require_auth=False)
        candles = payload.get("data", {}).get("candles", [])
        frame = pd.DataFrame(
            candles,
            columns=["timestamp", "open", "high", "low", "close", "volume", "open_interest"],
        )
        if frame.empty:
            return frame
        frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True)
        numeric_columns = ["open", "high", "low", "close", "volume", "open_interest"]
        for column in numeric_columns:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
        return frame.sort_values("timestamp").reset_index(drop=True)

    def get_positions(self) -> list[Position]:
        payload = self._request("GET", "/v2/portfolio/short-term-positions", require_auth=True)
        positions = []
        for row in payload.get("data", []):
            positions.append(
                Position(
                    symbol=row.get("trading_symbol") or row.get("symbol") or row.get("instrument_token", ""),
                    quantity=int(row.get("quantity", 0)),
                    average_price=float(row["average_price"]) if row.get("average_price") is not None else None,
                    last_price=float(row["last_price"]) if row.get("last_price") is not None else None,
                    pnl=float(row["pnl"]) if row.get("pnl") is not None else None,
                    raw=row,
                )
            )
        return positions

    def get_funds(self) -> FundsSnapshot:
        payload = self._request("GET", "/v2/user/get-funds-and-margin", require_auth=True)
        data = payload.get("data", {})
        if not isinstance(data, dict):
            raise UpstoxError("Upstox funds payload did not contain a data object.")

        equity = data.get("equity", {}) if isinstance(data.get("equity"), dict) else {}
        funds = data.get("funds", {}) if isinstance(data.get("funds"), dict) else {}

        available_cash = next(
            (
                value
                for value in (
                    self._to_float_or_none(equity.get("available_margin")),
                    self._to_float_or_none(equity.get("available_cash")),
                    self._to_float_or_none(data.get("available_margin")),
                    self._to_float_or_none(data.get("available_cash")),
                    self._to_float_or_none(funds.get("available_cash")),
                    self._to_float_or_none(funds.get("available_margin")),
                )
                if value is not None
            ),
            None,
        )
        if available_cash is None:
            raise UpstoxError("Upstox funds payload did not contain an available cash value.")

        utilized_margin = next(
            (
                value
                for value in (
                    self._to_float_or_none(equity.get("utilized_margin")),
                    self._to_float_or_none(equity.get("used_margin")),
                    self._to_float_or_none(data.get("utilized_margin")),
                    self._to_float_or_none(data.get("used_margin")),
                    self._to_float_or_none(funds.get("utilized_margin")),
                )
                if value is not None
            ),
            0.0,
        )
        opening_balance = next(
            (
                value
                for value in (
                    self._to_float_or_none(equity.get("opening_balance")),
                    self._to_float_or_none(data.get("opening_balance")),
                    self._to_float_or_none(funds.get("opening_balance")),
                )
                if value is not None
            ),
            None,
        )

        return FundsSnapshot(
            available_cash=available_cash,
            utilized_margin=utilized_margin,
            opening_balance=opening_balance,
            raw=data,
        )

    def get_full_market_quote(self, symbol: str) -> dict[str, Any]:
        instrument_key = self._resolve_instrument_key(symbol)
        payload = self._request(
            "GET",
            "/v2/market-quote/quotes",
            require_auth=True,
            params={"instrument_key": instrument_key},
        )
        row = self._extract_first_data_row(payload)
        row.setdefault("instrument_key", instrument_key)
        return row

    def get_ohlc_quote(self, symbol: str, *, interval: str = "1d") -> dict[str, Any]:
        instrument_key = self._resolve_instrument_key(symbol)
        payload = self._request(
            "GET",
            "/v3/market-quote/ohlc",
            require_auth=True,
            params={"instrument_key": instrument_key, "interval": interval},
        )
        row = self._extract_first_data_row(payload)
        row.setdefault("instrument_key", instrument_key)
        return row

    def _normalize_tick(self, payload: dict[str, Any]) -> Tick:
        instrument_key = payload.get("instrumentKey") or payload.get("instrument_key") or payload.get("symbol") or ""
        last_price = (
            payload.get("ltpc", {}).get("ltp")
            or payload.get("last_price")
            or payload.get("lastPrice")
            or payload.get("ltp")
            or 0.0
        )
        volume = payload.get("ltpc", {}).get("ltq") or payload.get("volume")
        raw_timestamp = (
            payload.get("currentTs")
            or payload.get("timestamp")
            or payload.get("ltpc", {}).get("ltt")
            or datetime.now(UTC).isoformat()
        )
        timestamp = self._parse_tick_timestamp(raw_timestamp)
        return Tick(
            instrument_key=instrument_key,
            symbol=instrument_key,
            last_price=float(last_price),
            timestamp=timestamp,
            volume=int(volume) if volume is not None else None,
            raw=payload,
        )

    def _extract_ticks(self, payload: dict[str, Any]) -> list[Tick]:
        if not isinstance(payload, dict):
            return []

        direct_instrument = payload.get("instrumentKey") or payload.get("instrument_key") or payload.get("symbol")
        if direct_instrument:
            tick = self._normalize_tick(payload)
            return [tick] if tick.instrument_key and tick.last_price > 0 else []

        feeds = payload.get("feeds")
        if not isinstance(feeds, dict):
            return []

        ticks: list[Tick] = []
        for instrument_key, row in feeds.items():
            if not isinstance(row, dict):
                continue
            candidate = None
            if isinstance(row.get("ltpc"), dict):
                candidate = {"instrumentKey": instrument_key, **row}
            else:
                full_feed = row.get("fullFeed")
                market_feed = full_feed.get("marketFF") if isinstance(full_feed, dict) else None
                if isinstance(market_feed, dict) and isinstance(market_feed.get("ltpc"), dict):
                    candidate = {"instrumentKey": instrument_key, **market_feed}
            if candidate is None:
                continue
            tick = self._normalize_tick(candidate)
            if tick.instrument_key and tick.last_price > 0:
                ticks.append(tick)
        return ticks

    @staticmethod
    def _parse_tick_timestamp(raw_timestamp: Any) -> datetime:
        if isinstance(raw_timestamp, (int, float)):
            value = float(raw_timestamp)
            if value > 10_000_000_000:
                value /= 1000
            return datetime.fromtimestamp(value, UTC)

        text = str(raw_timestamp).strip()
        if text.isdigit():
            value = float(text)
            if value > 10_000_000_000:
                value /= 1000
            return datetime.fromtimestamp(value, UTC)

        return datetime.fromisoformat(text.replace("Z", "+00:00"))

    async def stream_ticks(self, symbols: list[str]) -> AsyncIterator[Tick]:
        try:
            import upstox_client as upstox_sdk
        except ImportError as error:  # pragma: no cover - depends on installed SDK extras.
            raise RuntimeError("upstox-python-sdk is required for websocket streaming.") from error

        if not self.access_token:
            raise UpstoxAuthError("UPSTOX_ACCESS_TOKEN is required for market-data streaming.")

        loop = asyncio.get_running_loop()
        reconnect_delay = 1.0
        instrument_keys = [self._resolve_instrument_key(symbol) for symbol in symbols]

        while True:
            queue: asyncio.Queue[Tick | Exception | None] = asyncio.Queue()
            configuration = upstox_sdk.Configuration()
            configuration.access_token = self._current_access_token()
            api_client = upstox_sdk.ApiClient(configuration)
            streamer = upstox_sdk.MarketDataStreamerV3(api_client, instrument_keys, "ltpc")

            def on_message(message: dict[str, Any]) -> None:
                for tick in self._extract_ticks(message):
                    loop.call_soon_threadsafe(queue.put_nowait, tick)

            def on_error(error: Exception) -> None:
                loop.call_soon_threadsafe(queue.put_nowait, error)

            streamer.on("message", on_message)
            streamer.on("error", on_error)

            try:
                streamer.connect()
                while True:
                    item = await queue.get()
                    if item is None:
                        return
                    if isinstance(item, Exception):
                        raise item
                    reconnect_delay = 1.0
                    yield item
            except asyncio.CancelledError:
                raise
            except Exception as error:
                if self._dynamic_access_token:
                    self._reload_access_token()
                LOGGER.warning(
                    "Upstox stream error for %s, reconnecting in %.1fs: %s",
                    ",".join(symbols),
                    reconnect_delay,
                    error,
                )
                await asyncio.sleep(reconnect_delay)
                reconnect_delay = min(reconnect_delay * 2, 30.0)
            finally:
                if hasattr(streamer, "disconnect"):
                    streamer.disconnect()
