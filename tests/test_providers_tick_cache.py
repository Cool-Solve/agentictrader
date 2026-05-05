from __future__ import annotations

from datetime import UTC, datetime, timedelta

from src.data.providers.tick_cache import TickCacheStore
from src.data.upstox_client import Tick


def _make_tick(price: float, *, at: datetime | None = None) -> Tick:
    return Tick(
        instrument_key="NSE_EQ|RELIANCE",
        symbol="RELIANCE",
        last_price=price,
        timestamp=at or datetime.now(UTC),
        volume=100,
    )


def test_set_and_get_returns_fresh_tick() -> None:
    store = TickCacheStore()
    tick = _make_tick(1500.0)
    store.set("RELIANCE", tick)
    result = store.get("RELIANCE", max_age_seconds=10.0)
    assert result is not None
    assert result.last_price == 1500.0


def test_get_returns_none_when_stale() -> None:
    store = TickCacheStore()
    old = _make_tick(1500.0, at=datetime.now(UTC) - timedelta(seconds=30))
    store.set("RELIANCE", old)
    assert store.get("RELIANCE", max_age_seconds=5.0) is None


def test_get_returns_none_for_unknown_symbol() -> None:
    store = TickCacheStore()
    assert store.get("UNKNOWN", max_age_seconds=10.0) is None


def test_set_is_case_insensitive() -> None:
    store = TickCacheStore()
    store.set("reliance", _make_tick(1500.0))
    assert store.get("RELIANCE", max_age_seconds=10.0) is not None
    assert store.get("Reliance", max_age_seconds=10.0) is not None
