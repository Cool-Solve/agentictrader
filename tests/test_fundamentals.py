from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from src.config import settings
from src.signals.fundamentals import fetch


class FakeUpstoxClient:
    def __init__(self) -> None:
        self.full_quote_calls = 0
        self.ohlc_calls = 0

    def get_full_market_quote(self, symbol: str) -> dict[str, object]:
        self.full_quote_calls += 1
        assert symbol == "RELIANCE"
        return {
            "instrument_key": "NSE_EQ|RELIANCE",
            "last_price": 1512.5,
            "ohlc": {"open": 1498.0, "high": 1520.0, "low": 1492.0, "close": 1500.0},
        }

    def get_ohlc_quote(self, symbol: str) -> dict[str, object]:
        self.ohlc_calls += 1
        assert symbol == "RELIANCE"
        return {"ohlc": {"high": 1520.0, "low": 1492.0, "close": 1500.0}}

    def close(self) -> None:
        return None


def test_fundamentals_fetch_maps_fields_and_uses_cache(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "CACHE_DIR", str(tmp_path / "cache"))
    now = datetime(2026, 1, 9, 10, 0, tzinfo=UTC)
    metadata_provider_calls = {"count": 0}

    def metadata_provider(symbol: str) -> dict[str, object]:
        metadata_provider_calls["count"] += 1
        assert symbol == "RELIANCE"
        return {"market_cap": 1_234_567_890.0, "sector": "Energy"}

    first_client = FakeUpstoxClient()
    first = fetch(
        "RELIANCE",
        client=first_client,
        metadata_provider=metadata_provider,
        now=now,
    )

    assert first.market_cap == 1_234_567_890.0
    assert first.sector == "Energy"
    assert first.day_high == 1520.0
    assert first.day_low == 1492.0
    assert first.day_change_pct == 0.833333
    assert first_client.full_quote_calls == 1
    assert first_client.ohlc_calls == 1
    assert metadata_provider_calls["count"] == 1

    second_client = FakeUpstoxClient()
    second = fetch(
        "RELIANCE",
        client=second_client,
        metadata_provider=metadata_provider,
        now=now + timedelta(minutes=30),
    )

    assert second == first
    assert second_client.full_quote_calls == 0
    assert second_client.ohlc_calls == 0
    assert metadata_provider_calls["count"] == 1
