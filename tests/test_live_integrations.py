from __future__ import annotations

import asyncio
import uuid
from datetime import date, timedelta

import httpx
import pytest
from qdrant_client import QdrantClient
from qdrant_client.http import models as qdrant_models

from src.config import settings
from src.data.marketaux_client import MarketauxClient
from src.data.rss_poller import RSSPoller
from src.data.upstox_auth import write_access_token
from src.data.upstox_client import UpstoxClient
from src.llm.clients import get_gemini_pro, get_groq


def _require_settings(*names: str) -> None:
    missing = [name for name in names if not getattr(settings, name)]
    if missing:
        pytest.skip(f"Missing required env vars: {', '.join(missing)}")


@pytest.mark.network
def test_upstox_public_historical_candles_live() -> None:
    client = UpstoxClient()
    to_ts = date.today() - timedelta(days=1)
    from_ts = to_ts - timedelta(days=10)
    frame = client.get_candles("NSE_INDEX|Nifty 50", "1d", from_ts, to_ts)
    client.close()

    assert not frame.empty
    assert {"timestamp", "open", "high", "low", "close", "volume", "open_interest"} <= set(frame.columns)


@pytest.mark.network
def test_upstox_authenticated_profile_live() -> None:
    _require_settings("UPSTOX_ACCESS_TOKEN")
    response = httpx.get(
        "https://api.upstox.com/v2/user/profile",
        headers={
            "Accept": "application/json",
            "Authorization": f"Bearer {settings.UPSTOX_ACCESS_TOKEN}",
        },
        timeout=20.0,
    )
    response.raise_for_status()
    payload = response.json()

    assert payload["status"] == "success"
    assert payload["data"]["user_id"]
    assert payload["data"]["user_name"]


@pytest.mark.network
def test_upstox_positions_live_via_wrapper() -> None:
    _require_settings("UPSTOX_ACCESS_TOKEN")
    client = UpstoxClient()
    positions = client.get_positions()
    client.close()

    assert isinstance(positions, list)
    assert all(position.symbol is not None for position in positions)


@pytest.mark.network
def test_upstox_positions_live_via_token_file(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    _require_settings("UPSTOX_ACCESS_TOKEN")
    token_path = tmp_path / "upstox-token"
    write_access_token(settings.UPSTOX_ACCESS_TOKEN, path=token_path)
    monkeypatch.setattr(settings, "UPSTOX_ACCESS_TOKEN_FILE", str(token_path))
    monkeypatch.setattr(settings, "UPSTOX_ACCESS_TOKEN", "")

    client = UpstoxClient()
    positions = client.get_positions()
    client.close()

    assert isinstance(positions, list)


@pytest.mark.asyncio
@pytest.mark.network
async def test_upstox_stream_ticks_live() -> None:
    _require_settings("UPSTOX_ACCESS_TOKEN")
    client = UpstoxClient()
    tick_stream = client.stream_ticks(["NSE_EQ|RELIANCE"])
    try:
        try:
            tick = await asyncio.wait_for(anext(tick_stream), timeout=30)
        except TimeoutError:
            pytest.skip("Upstox websocket yielded no live tick within 30 seconds.")
    finally:
        await tick_stream.aclose()
        client.close()

    assert tick.instrument_key
    assert tick.last_price > 0


@pytest.mark.network
def test_marketaux_watchlist_live() -> None:
    _require_settings("MARKETAUX_API_KEY")
    client = MarketauxClient()
    try:
        headlines = client.fetch_watchlist(["RELIANCE", "INFY"], limit=2)
    finally:
        client.close()

    assert headlines
    assert all(headline["source"] == "marketaux" for headline in headlines)
    assert all(headline["url"] for headline in headlines)


@pytest.mark.network
def test_finnhub_quote_live() -> None:
    _require_settings("FINNHUB_API_KEY")
    response = httpx.get(
        "https://finnhub.io/api/v1/quote",
        params={"symbol": "AAPL", "token": settings.FINNHUB_API_KEY},
        timeout=20.0,
    )
    response.raise_for_status()
    payload = response.json()

    assert payload["c"] is not None
    assert payload["t"] > 0


@pytest.mark.network
def test_qdrant_live_roundtrip() -> None:
    _require_settings("QDRANT_URL", "QDRANT_API_KEY")
    client = QdrantClient(url=settings.QDRANT_URL, api_key=settings.QDRANT_API_KEY)
    collection_name = f"smoke_{uuid.uuid4().hex[:10]}"

    try:
        client.create_collection(
            collection_name=collection_name,
            vectors_config=qdrant_models.VectorParams(
                size=4,
                distance=qdrant_models.Distance.COSINE,
            ),
        )
        client.upsert(
            collection_name=collection_name,
            points=[
                qdrant_models.PointStruct(
                    id=1,
                    vector=[0.1, 0.2, 0.3, 0.4],
                    payload={"kind": "smoke"},
                )
            ],
        )
        count = client.count(collection_name=collection_name).count
        assert count == 1
    finally:
        client.delete_collection(collection_name=collection_name)


@pytest.mark.asyncio
@pytest.mark.network
async def test_livemint_rss_live_returns_entries() -> None:
    poller = RSSPoller()
    try:
        headlines = await poller.fetch_feed("livemint", poller.feeds["livemint"])
    finally:
        await poller.close()

    assert headlines
    assert headlines[0]["source"] == "livemint"


@pytest.mark.asyncio
@pytest.mark.network
async def test_moneycontrol_rss_live_degrades_gracefully() -> None:
    poller = RSSPoller()
    try:
        headlines = await poller.fetch_feed("moneycontrol", poller.feeds["moneycontrol"])
    finally:
        await poller.close()

    assert isinstance(headlines, list)


@pytest.mark.asyncio
@pytest.mark.network
async def test_economictimes_rss_live_returns_entries() -> None:
    poller = RSSPoller()
    try:
        headlines = await poller.fetch_feed("economictimes", poller.feeds["economictimes"])
    finally:
        await poller.close()

    assert headlines
    assert headlines[0]["source"] == "economictimes"


@pytest.mark.asyncio
@pytest.mark.network
async def test_businessline_rss_live_returns_entries() -> None:
    poller = RSSPoller()
    try:
        headlines = await poller.fetch_feed("businessline", poller.feeds["businessline"])
    finally:
        await poller.close()

    assert headlines
    assert headlines[0]["source"] == "businessline"


@pytest.mark.network
def test_gemini_live_embed_smoke() -> None:
    _require_settings("GOOGLE_API_KEY")
    response = get_gemini_pro().models.embed_content(contents="agentic trader smoke test")
    embeddings = getattr(response, "embeddings", None) or []

    assert embeddings
    assert getattr(embeddings[0], "values", None)


@pytest.mark.network
def test_gemini_live_generate_smoke() -> None:
    _require_settings("GOOGLE_API_KEY")
    response = get_gemini_pro().models.generate_content(
        contents="Reply with the single word ok.",
        config={"temperature": 0},
    )
    text = getattr(response, "text", "") or ""

    assert text.strip()


@pytest.mark.network
def test_groq_live_completion_smoke() -> None:
    _require_settings("GROQ_API_KEY")
    response = get_groq().chat.completions.create(
        messages=[{"role": "user", "content": "Reply with ok"}],
        max_tokens=5,
        temperature=0,
    )

    assert response.choices
    assert response.choices[0].message.content
