from __future__ import annotations

import json
import sys
import types

from fastapi.testclient import TestClient

from src.config import settings
from src.dashboard.seed import seed_dashboard_demo_day


def _install_test_stubs() -> None:
    sys.modules.setdefault("feedparser", types.SimpleNamespace(parse=lambda *_args, **_kwargs: {}))


def _create_client() -> TestClient:
    _install_test_stubs()
    from dashboard_v2.server.main import create_app

    return TestClient(create_app())


def _seed_dashboard(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(settings, "CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(settings, "TELEGRAM_OWNER_CHAT_ID", "12345")
    monkeypatch.setattr(settings, "TELEGRAM_CHAT_ID", "12345")
    seed_dashboard_demo_day()


def test_watchlist_route_uses_effective_watchlist(tmp_path, monkeypatch) -> None:
    _seed_dashboard(tmp_path, monkeypatch)
    overrides_path = tmp_path / "data" / "watchlist_overrides.json"
    overrides_path.parent.mkdir(parents=True, exist_ok=True)
    overrides_path.write_text(json.dumps({"added": ["IOC"], "removed": ["INFY"]}))

    with _create_client() as client:
        response = client.get("/api/watchlist")

    assert response.status_code == 200
    rows = response.json()
    symbols = [row["symbol"] for row in rows]

    assert "IOC" in symbols
    assert "INFY" not in symbols

    ioc_row = next(row for row in rows if row["symbol"] == "IOC")
    assert ioc_row["freshness_state"] == "missing"


def test_health_route_returns_payload(tmp_path, monkeypatch) -> None:
    _seed_dashboard(tmp_path, monkeypatch)

    with _create_client() as client:
        response = client.get("/api/health")

    assert response.status_code == 200
    payload = response.json()
    assert "heartbeats" in payload
    assert isinstance(payload["heartbeats"], list)


def test_news_sources_route_returns_payload(tmp_path, monkeypatch) -> None:
    _seed_dashboard(tmp_path, monkeypatch)

    with _create_client() as client:
        response = client.get("/api/news/sources")

    assert response.status_code == 200
    payload = response.json()
    assert isinstance(payload, list)
    assert any(row["source"] == "livemint" for row in payload)
    assert any(row["source"] == "marketaux" for row in payload)
    assert all("next_check_at" in row for row in payload)


def test_refresh_symbol_route_calls_snapshot_refresh(tmp_path, monkeypatch) -> None:
    _seed_dashboard(tmp_path, monkeypatch)
    calls: list[tuple[list[str], str]] = []
    _install_test_stubs()
    from dashboard_v2.server.routers import watchlist as watchlist_router

    def fake_refresh(symbols: list[str], *, reason: str) -> dict[str, object]:
        calls.append((symbols, reason))
        return {
            "requested": symbols,
            "refreshed": [{"symbol": symbols[0], "generated_at": "2026-04-13T09:30:00+00:00"}],
            "errors": [],
        }

    monkeypatch.setattr(watchlist_router, "_refresh_watchlist_symbols", fake_refresh)

    with _create_client() as client:
        response = client.post("/api/watchlist/refresh/ICICIBANK")

    assert response.status_code == 200
    assert calls == [(["ICICIBANK"], "dashboard_refresh")]
    payload = response.json()
    assert payload["ok"] is True
    assert payload["refreshed"][0]["symbol"] == "ICICIBANK"


def test_refresh_missing_scope_targets_only_missing_symbols(tmp_path, monkeypatch) -> None:
    _seed_dashboard(tmp_path, monkeypatch)
    requested_symbols: list[str] = []
    _install_test_stubs()
    from dashboard_v2.server.routers import watchlist as watchlist_router

    def fake_refresh(symbols: list[str], *, reason: str) -> dict[str, object]:
        requested_symbols.extend(symbols)
        return {
            "requested": symbols,
            "refreshed": [],
            "errors": [],
        }

    monkeypatch.setattr(watchlist_router, "_refresh_watchlist_symbols", fake_refresh)

    with _create_client() as client:
        response = client.post("/api/watchlist/refresh?scope=missing")

    assert response.status_code == 200
    assert "ICICIBANK" in requested_symbols
    assert "RELIANCE" not in requested_symbols
    assert "HDFCBANK" not in requested_symbols
    assert "INFY" not in requested_symbols
