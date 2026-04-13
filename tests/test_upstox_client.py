from __future__ import annotations

from datetime import date
import sys
from types import SimpleNamespace

import httpx
import pandas as pd
import pytest

from src.data import upstox_client as upstox_module
from src.data.upstox_client import FundsSnapshot, UpstoxAuthError, UpstoxClient


def test_get_candles_parses_handcrafted_fixture() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/v3/historical-candle/NSE_EQ|RELIANCE/minutes/1/2026-01-10/2026-01-09")
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {
                    "candles": [
                        ["2026-01-09T09:15:00+05:30", "1400.0", "1404.5", "1398.5", "1402.0", "10000", "0"],
                        ["2026-01-09T09:16:00+05:30", "1402.0", "1405.0", "1401.0", "1404.0", "12000", "0"]
                    ]
                },
            },
        )

    client = UpstoxClient(http_client=httpx.Client(base_url="https://api.upstox.com", transport=httpx.MockTransport(handler)))
    frame = client.get_candles("NSE_EQ|RELIANCE", "1m", date(2026, 1, 9), date(2026, 1, 10))

    assert isinstance(frame, pd.DataFrame)
    assert list(frame.columns) == ["timestamp", "open", "high", "low", "close", "volume", "open_interest"]
    assert frame.shape == (2, 7)
    assert frame.iloc[0]["close"] == 1402.0
    client.close()


def test_get_positions_raises_typed_auth_error() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401,
            json={"status": "error", "errors": [{"errorCode": "UDAPI100050", "message": "Access token expired"}]},
        )

    client = UpstoxClient(
        access_token="expired-token",
        http_client=httpx.Client(base_url="https://api.upstox.com", transport=httpx.MockTransport(handler)),
    )

    with pytest.raises(UpstoxAuthError):
        client.get_positions()
    client.close()


def test_get_funds_parses_available_cash_snapshot() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/v2/user/get-funds-and-margin")
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {
                    "equity": {
                        "available_margin": "152340.75",
                        "utilized_margin": "10200.25",
                        "opening_balance": "170000.00",
                    }
                },
            },
        )

    client = UpstoxClient(
        access_token="token",
        http_client=httpx.Client(base_url="https://api.upstox.com", transport=httpx.MockTransport(handler)),
    )
    funds = client.get_funds()

    assert isinstance(funds, FundsSnapshot)
    assert funds.available_cash == 152340.75
    assert funds.utilized_margin == 10200.25
    assert funds.opening_balance == 170000.0
    client.close()


@pytest.mark.asyncio
async def test_stream_ticks_reconnects_after_stream_error(monkeypatch: pytest.MonkeyPatch) -> None:
    events = {"connects": 0, "disconnects": 0}

    class FakeConfiguration:
        def __init__(self) -> None:
            self.access_token = ""

    class FakeApiClient:
        def __init__(self, configuration: FakeConfiguration) -> None:
            self.configuration = configuration

    class FakeStreamer:
        def __init__(self, api_client: FakeApiClient, instrument_keys: list[str], mode: str) -> None:
            self.handlers: dict[str, object] = {}

        def on(self, event: str, handler: object) -> None:
            self.handlers[event] = handler

        def connect(self) -> None:
            events["connects"] += 1
            if events["connects"] == 1:
                self.handlers["error"](RuntimeError("temporary disconnect"))
                return
            self.handlers["message"](
                {
                    "instrumentKey": "NSE_EQ|RELIANCE",
                    "ltp": 1401.5,
                    "timestamp": "2026-01-09T09:15:00+05:30",
                }
            )

        def disconnect(self) -> None:
            events["disconnects"] += 1

    async def fake_sleep(_: float) -> None:
        return None

    monkeypatch.setitem(
        sys.modules,
        "upstox_client",
        SimpleNamespace(
            Configuration=FakeConfiguration,
            ApiClient=FakeApiClient,
            MarketDataStreamerV3=FakeStreamer,
        ),
    )
    monkeypatch.setattr(upstox_module.asyncio, "sleep", fake_sleep)

    client = UpstoxClient(access_token="token")
    tick_stream = client.stream_ticks(["NSE_EQ|RELIANCE"])

    tick = await anext(tick_stream)

    assert tick.instrument_key == "NSE_EQ|RELIANCE"
    assert tick.last_price == 1401.5
    assert events["connects"] == 2
    await tick_stream.aclose()


def test_normalize_tick_accepts_numeric_string_timestamp() -> None:
    client = UpstoxClient(access_token="token")
    tick = client._normalize_tick(  # type: ignore[attr-defined]
        {
            "instrumentKey": "NSE_EQ|RELIANCE",
            "ltp": 1401.5,
            "timestamp": "1713167100000",
        }
    )
    client.close()

    assert tick.instrument_key == "NSE_EQ|RELIANCE"
    assert tick.timestamp.year >= 2024


def test_extract_ticks_ignores_market_info_messages() -> None:
    client = UpstoxClient(access_token="token")
    ticks = client._extract_ticks(  # type: ignore[attr-defined]
        {
            "currentTs": 1713167100000,
            "marketInfo": {"segmentStatus": {"NSE_EQ": "NORMAL_OPEN"}},
        }
    )
    client.close()

    assert ticks == []
