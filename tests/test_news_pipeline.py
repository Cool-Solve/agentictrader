from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from qdrant_client import QdrantClient
from qdrant_client.http import models as qdrant_models

from src.config import settings
from src.data.rss_poller import RSSPoller
from src.journal.sqlite_store import count_rows, list_service_heartbeats, list_system_events, upsert_service_heartbeat
from src.news import gemini_deep_pass
from src.news import pipeline as news_pipeline_module
from src.news.pipeline import NewsBrief, NewsPipeline, RawHeadline
from src.tools import memory
from src.vector_store import DEFAULT_EMBEDDING_DIMENSIONS, get_qdrant_client


@pytest.mark.asyncio
async def test_news_pipeline_processes_material_headlines_end_to_end(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    poller = RSSPoller()
    moneycontrol = Path("tests/fixtures/rss_moneycontrol.xml").read_text()
    livemint = Path("tests/fixtures/rss_livemint.xml").read_text()

    parsed = poller.parse_feed_text(moneycontrol, "moneycontrol") + poller.parse_feed_text(livemint, "livemint")
    assert len(parsed) == 10
    assert poller.store_headlines(parsed) == 10

    canned = json.loads(Path("tests/fixtures/news_briefs_canned.json").read_text())
    ids_by_title = {headline["title"]: headline["id"] for headline in parsed}
    canned_by_title = {item["title"]: item for item in canned}
    material_titles = set(canned_by_title)

    def materiality_checker(headline: RawHeadline, watchlist: list[str]) -> bool:
        return headline.title in material_titles and any(symbol in watchlist for symbol in ["RELIANCE", "HDFCBANK", "INFY"])

    async def deep_pass_processor(headline: RawHeadline) -> NewsBrief:
        payload = dict(canned_by_title[headline.title])
        payload["headline_id"] = ids_by_title[headline.title]
        payload["generated_at"] = datetime.now(UTC).isoformat()
        del payload["title"]
        return NewsBrief.model_validate(payload)

    qdrant = QdrantClient(location=":memory:")
    pipeline = NewsPipeline(
        qdrant_client=qdrant,
        materiality_checker=materiality_checker,
        deep_pass_processor=deep_pass_processor,
        embedding_provider=lambda _: [0.1] * 8,
    )

    briefs = await pipeline.drain_pending()

    assert len(briefs) == 3
    assert count_rows("news_briefs") == 3
    assert qdrant.count(collection_name=settings.QDRANT_COLLECTION_NEWS).count == 3


@pytest.mark.asyncio
async def test_gemini_parse_failure_falls_to_heuristic(monkeypatch: pytest.MonkeyPatch) -> None:
    headline = RawHeadline(
        id="headline-1",
        source="moneycontrol",
        url="https://example.com/headline-1",
        title="RELIANCE surges after strong Q4 earnings beat",
        body="Reliance Industries shares gained after better than expected quarterly earnings.",
        fetched_at=datetime.now(UTC),
    )

    async def fake_gemini(prompt: str) -> str:
        return "{not-valid-json"

    monkeypatch.setattr(gemini_deep_pass, "_generate_with_gemini", fake_gemini)

    brief = await gemini_deep_pass.process(headline)

    assert brief.headline_id == headline.id
    # Heuristic fallback produces a brief based on keyword matching
    assert isinstance(brief.tickers, list)


@pytest.mark.asyncio
async def test_groq_gate_success_stores_brief(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.news import groq_gate

    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "GROQ_GATE_ENABLED", True)

    headline = RawHeadline(
        id="headline-gate-1",
        source="moneycontrol",
        url="https://example.com/headline-gate-1",
        title="RELIANCE surges after strong Q4 earnings beat",
        body="Reliance Industries shares gained after better than expected quarterly earnings.",
        fetched_at=datetime.now(UTC),
    )

    canned_brief = NewsBrief(
        headline_id=headline.id,
        tickers=["RELIANCE"],
        event_type="earnings",
        direction="bullish",
        magnitude=4,
        time_sensitivity="intraday",
        rationale="Strong Q4 earnings beat expectations.",
        counter_considerations="Market may have already priced in the beat.",
        generated_at=datetime.now(UTC),
    )
    canned_trace = groq_gate.GroqGateTrace(
        model="qwen/qwen3-32b",
        status="accepted",
        latency_ms=150.0,
        prompt="test",
        raw_text="{}",
        payload=canned_brief.model_dump(mode="json"),
    )

    async def fake_groq_gate(h, *, article_text=None):
        return canned_brief, canned_trace

    monkeypatch.setattr(groq_gate, "process_with_trace", fake_groq_gate)

    # Stub article scraping
    async def no_scrape(url):
        return None
    monkeypatch.setattr("src.news.article_scraper.fetch_article_text", no_scrape)

    qdrant = QdrantClient(location=":memory:")
    pipeline = NewsPipeline(qdrant_client=qdrant, embedding_provider=lambda _: [0.1] * 8)

    brief = await pipeline._run_deep_pass(headline)

    assert brief is not None
    assert brief.headline_id == headline.id
    assert brief.direction == "bullish"
    assert count_rows("news_briefs") == 1


@pytest.mark.asyncio
async def test_groq_gate_failure_falls_to_gemini(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.news import groq_gate

    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "GROQ_GATE_ENABLED", True)

    headline = RawHeadline(
        id="headline-gate-2",
        source="moneycontrol",
        url="https://example.com/headline-gate-2",
        title="RELIANCE surges after strong Q4 earnings beat",
        body="Reliance Industries shares gained.",
        fetched_at=datetime.now(UTC),
    )

    async def failing_groq_gate(h, *, article_text=None):
        raise RuntimeError("Groq rate limit hit")

    monkeypatch.setattr(groq_gate, "process_with_trace", failing_groq_gate)

    canned_brief = NewsBrief(
        headline_id=headline.id,
        tickers=["RELIANCE"],
        event_type="earnings",
        direction="bullish",
        magnitude=4,
        time_sensitivity="intraday",
        rationale="Gemini analysis.",
        counter_considerations="None.",
        generated_at=datetime.now(UTC),
    )

    async def fake_deep_pass(h, article_text=None):
        from src.news.gemini_deep_pass import DeepPassTrace
        return canned_brief, DeepPassTrace(
            provider="gemini", model="gemini-test", status="accepted",
            latency_ms=200.0, prompt="test", raw_text="{}", payload={},
        )

    # Stub article scraping
    async def no_scrape(url):
        return None
    monkeypatch.setattr("src.news.article_scraper.fetch_article_text", no_scrape)

    qdrant = QdrantClient(location=":memory:")
    pipeline = NewsPipeline(
        qdrant_client=qdrant,
        deep_pass_processor=fake_deep_pass,
        embedding_provider=lambda _: [0.1] * 8,
    )

    brief = await pipeline._run_deep_pass(headline)

    assert brief is not None
    assert brief.headline_id == headline.id
    assert count_rows("news_briefs") == 1


@pytest.mark.asyncio
async def test_groq_gate_disabled_skips_to_gemini(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "GROQ_GATE_ENABLED", False)

    headline = RawHeadline(
        id="headline-gate-3",
        source="moneycontrol",
        url="https://example.com/headline-gate-3",
        title="RELIANCE surges after strong Q4 earnings beat",
        body="Reliance Industries shares gained.",
        fetched_at=datetime.now(UTC),
    )

    canned_brief = NewsBrief(
        headline_id=headline.id,
        tickers=["RELIANCE"],
        event_type="earnings",
        direction="bullish",
        magnitude=4,
        time_sensitivity="intraday",
        rationale="Gemini analysis.",
        counter_considerations="None.",
        generated_at=datetime.now(UTC),
    )

    async def fake_deep_pass(h, article_text=None):
        from src.news.gemini_deep_pass import DeepPassTrace
        return canned_brief, DeepPassTrace(
            provider="gemini", model="gemini-test", status="accepted",
            latency_ms=200.0, prompt="test", raw_text="{}", payload={},
        )

    # Stub article scraping
    async def no_scrape(url):
        return None
    monkeypatch.setattr("src.news.article_scraper.fetch_article_text", no_scrape)

    qdrant = QdrantClient(location=":memory:")
    pipeline = NewsPipeline(
        qdrant_client=qdrant,
        deep_pass_processor=fake_deep_pass,
        embedding_provider=lambda _: [0.1] * 8,
    )

    brief = await pipeline._run_deep_pass(headline)

    assert brief is not None
    assert brief.headline_id == headline.id
    assert count_rows("news_briefs") == 1


def test_pipeline_coerces_existing_newsbrief_instances() -> None:
    pipeline = NewsPipeline()
    brief = NewsBrief(
        headline_id="headline-1",
        tickers=["RELIANCE"],
        event_type="earnings",
        direction="bullish",
        magnitude=4,
        time_sensitivity="intraday",
        rationale="Already structured.",
        counter_considerations="None.",
        generated_at=datetime.now(UTC),
    )

    normalized, trace = pipeline._coerce_deep_pass_result((brief, {"provider": "test"}))

    assert normalized == brief
    assert trace["provider"] == "test"


@pytest.mark.asyncio
async def test_default_qdrant_client_is_shared_with_memory_recall(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "QDRANT_URL", "")
    monkeypatch.setattr(settings, "QDRANT_API_KEY", "")
    monkeypatch.setattr(settings, "GOOGLE_API_KEY", "")

    pipeline = NewsPipeline(
        watchlist=["RELIANCE"],
        materiality_checker=lambda headline, watchlist: True,
        deep_pass_processor=lambda headline: asyncio.sleep(
            0,
            result=NewsBrief(
                headline_id=headline.id,
                tickers=["RELIANCE"],
                event_type="earnings",
                direction="bullish",
                magnitude=4,
                time_sensitivity="intraday",
                rationale="Shared local Qdrant store test.",
                counter_considerations="None.",
                generated_at=datetime.now(UTC),
            ),
        ),
    )
    headline = RawHeadline(
        id="shared-qdrant-headline",
        source="livemint",
        url="https://example.com/shared-qdrant",
        title="RELIANCE shared qdrant test",
        body="Shared memory recall test",
        fetched_at=datetime.now(UTC),
    )

    await pipeline.process_one(headline)
    recalled = memory.recall("RELIANCE")

    assert any(match["collection"] == settings.QDRANT_COLLECTION_NEWS for match in recalled.value["matches"])


@pytest.mark.asyncio
async def test_local_qdrant_collection_is_recreated_when_vector_size_changes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "QDRANT_URL", "")
    monkeypatch.setattr(settings, "QDRANT_API_KEY", "")
    monkeypatch.setattr(settings, "GOOGLE_API_KEY", "")

    client = get_qdrant_client()
    client.create_collection(
        collection_name=settings.QDRANT_COLLECTION_NEWS,
        vectors_config=qdrant_models.VectorParams(size=8, distance=qdrant_models.Distance.COSINE),
    )
    pipeline = NewsPipeline(
        watchlist=["RELIANCE"],
        materiality_checker=lambda headline, watchlist: True,
        deep_pass_processor=lambda headline: asyncio.sleep(
            0,
            result=NewsBrief(
                headline_id=headline.id,
                tickers=["RELIANCE"],
                event_type="earnings",
                direction="bullish",
                magnitude=4,
                time_sensitivity="intraday",
                rationale="Recreate local collection.",
                counter_considerations="None.",
                generated_at=datetime.now(UTC),
            ),
        ),
    )

    await pipeline.process_one(
        RawHeadline(
            id="recreate-collection-headline",
            source="livemint",
            url="https://example.com/recreate-collection",
            title="RELIANCE recreate collection",
            body="Vector size mismatch test",
            fetched_at=datetime.now(UTC),
        )
    )

    assert client.count(collection_name=settings.QDRANT_COLLECTION_NEWS).count == 1
    collection_info = client.get_collection(settings.QDRANT_COLLECTION_NEWS)
    assert collection_info.config.params.vectors.size == DEFAULT_EMBEDDING_DIMENSIONS


def test_marketaux_poll_due_respects_interval(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "MARKETAUX_POLL_INTERVAL_SECONDS", 240)
    now = datetime(2026, 4, 13, 9, 15, tzinfo=UTC)

    assert news_pipeline_module._marketaux_poll_due(last_polled_at=None, now=now) is True
    assert news_pipeline_module._marketaux_poll_due(last_polled_at=now - timedelta(seconds=60), now=now) is False
    assert news_pipeline_module._marketaux_poll_due(last_polled_at=now - timedelta(seconds=240), now=now) is True


def test_heuristic_payload_avoids_false_positive_ticker_matches(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "WATCHLIST", "LT,RELIANCE")
    headline = RawHeadline(
        id="headline-false-positive",
        source="economictimes",
        url="https://example.com/headline-false-positive",
        title="RMZ to invest USD 35bn to build digital infra, housing, commercial projects, exploring IPO",
        body="The heavy reliance on the Middle East makes alternative markets difficult for exporters.",
        fetched_at=datetime.now(UTC),
    )

    payload = gemini_deep_pass._heuristic_payload(headline)

    assert payload["tickers"] == []
    assert payload["direction"] == "neutral"
    assert payload["magnitude"] == 1


def test_heuristic_payload_matches_lt_aliases(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "WATCHLIST", "LT")
    headline = RawHeadline(
        id="headline-lt-alias",
        source="moneycontrol",
        url="https://example.com/headline-lt-alias",
        title="L&T wins a large infrastructure order",
        body="Larsen & Toubro said the order improves visibility for the next few quarters.",
        fetched_at=datetime.now(UTC),
    )

    payload = gemini_deep_pass._heuristic_payload(headline)

    assert payload["tickers"] == ["LT"]
    assert payload["direction"] == "bullish"
    assert payload["magnitude"] == 3


@pytest.mark.asyncio
async def test_run_forever_once_does_not_emit_preview_only_briefs_on_marketaux_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "QDRANT_URL", "")
    monkeypatch.setattr(settings, "QDRANT_API_KEY", "")

    gemini_calls = {"count": 0}

    class FakeRSSPoller:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def poll_once(self) -> int:
            return 0

        async def close(self) -> None:
            return None

    class FakeMarketauxClient:
        def __init__(self, *args, **kwargs) -> None:
            self.api_key = "configured"

        def ingest_watchlist(self, symbols: list[str], *, limit: int = 20, raise_on_error: bool = False) -> int:
            raise RuntimeError("simulated marketaux outage")

        def close(self) -> None:
            return None

    async def fake_drain_pending(self, limit: int = 50) -> list[NewsBrief]:
        return []

    async def fake_gemini_process(headline: RawHeadline) -> NewsBrief:
        gemini_calls["count"] += 1
        return NewsBrief(
            headline_id=headline.id,
            tickers=["RELIANCE"],
            event_type="earnings",
            direction="bullish",
            magnitude=4,
            time_sensitivity="intraday",
            rationale="preview only",
            counter_considerations="preview only",
            generated_at=datetime.now(UTC),
        )

    monkeypatch.setattr(news_pipeline_module, "RSSPoller", FakeRSSPoller)
    monkeypatch.setattr(news_pipeline_module, "MarketauxClient", FakeMarketauxClient)
    monkeypatch.setattr(news_pipeline_module.NewsPipeline, "drain_pending", fake_drain_pending)
    monkeypatch.setattr(gemini_deep_pass, "process", fake_gemini_process)

    briefs = await news_pipeline_module.run_forever(once=True, symbols=["RELIANCE"])

    assert briefs == []
    assert gemini_calls["count"] == 0


@pytest.mark.asyncio
async def test_run_forever_once_records_source_heartbeats(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "QDRANT_URL", "")
    monkeypatch.setattr(settings, "QDRANT_API_KEY", "")

    class FakeRSSPoller:
        def __init__(self, *args, source_status_recorder=None, **kwargs) -> None:
            self.source_status_recorder = source_status_recorder

        async def poll_once(self) -> int:
            assert self.source_status_recorder is not None
            self.source_status_recorder(
                "moneycontrol",
                "ok",
                {
                    "kind": "rss",
                    "headlines_seen": 3,
                    "check_interval_seconds": 30,
                },
            )
            return 3

        async def close(self) -> None:
            return None

    class FakeMarketauxClient:
        def __init__(self, *args, **kwargs) -> None:
            self.api_key = "configured"

        def ingest_watchlist(self, symbols: list[str], *, limit: int = 20, raise_on_error: bool = False) -> int:
            return 2

        def close(self) -> None:
            return None

    async def fake_drain_pending(self, limit: int = 50) -> list[NewsBrief]:
        return []

    monkeypatch.setattr(news_pipeline_module, "RSSPoller", FakeRSSPoller)
    monkeypatch.setattr(news_pipeline_module, "MarketauxClient", FakeMarketauxClient)
    monkeypatch.setattr(news_pipeline_module.NewsPipeline, "drain_pending", fake_drain_pending)

    briefs = await news_pipeline_module.run_forever(once=True, symbols=["RELIANCE"])
    heartbeats = {row["service"]: row for row in list_service_heartbeats()}

    assert briefs == []
    assert heartbeats["news_source:moneycontrol"]["status"] == "ok"
    assert heartbeats["news_source:marketaux"]["status"] == "ok"
    assert heartbeats["news_source:marketaux"]["payload"]["headlines_inserted"] == 2


@pytest.mark.asyncio
async def test_backfill_sources_once_detects_gap_and_logs_event(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    from src.news.backfill import backfill_sources_once
    from src.data.marketaux_client import MarketauxClient
    from src.data.rss_poller import RSSPoller

    stale_at = datetime.now(UTC) - timedelta(minutes=30)
    upsert_service_heartbeat(
        {
            "service": "news_source:marketaux",
            "status": "ok",
            "last_seen_at": stale_at,
            "payload": {"check_interval_seconds": 240},
        }
    )
    upsert_service_heartbeat(
        {
            "service": "news_source:moneycontrol",
            "status": "ok",
            "last_seen_at": stale_at,
            "payload": {"check_interval_seconds": 30},
        }
    )

    captured: dict[str, object] = {}

    class FakeMarketauxClient:
        api_key = "test"

        def ingest_watchlist(self, symbols, *, limit, raise_on_error, published_after):
            captured["marketaux_symbols"] = list(symbols)
            captured["marketaux_published_after"] = published_after
            return 3

    class FakeRSSPoller:
        feeds = RSSPoller.feeds

        async def poll_once(self):
            captured["rss_poll_once_called"] = True
            return 5

    class FakeYFinancePoller:
        async def backfill_all_once(self):
            captured["yfinance_called"] = True
            return 0

    class FakePipeline:
        def __init__(self):
            self.events: list[dict] = []

        def _record_event(self, event_type, *, level="info", payload=None, **_):
            self.events.append({"event_type": event_type, "level": level, "payload": payload or {}})

    pipeline = FakePipeline()
    interval_by_source = {source: 30 for source in RSSPoller.feeds}
    interval_by_source["marketaux"] = 240
    interval_by_source["yfinance"] = 180

    summaries = await backfill_sources_once(
        pipeline=pipeline,
        rss_poller=FakeRSSPoller(),
        marketaux_client=FakeMarketauxClient(),
        yfinance_poller=FakeYFinancePoller(),
        symbols=["RELIANCE"],
        interval_by_source=interval_by_source,
    )

    assert "marketaux" in summaries
    assert "moneycontrol" in summaries
    assert captured.get("rss_poll_once_called") is True
    assert captured["marketaux_symbols"] == ["RELIANCE"]
    assert isinstance(captured["marketaux_published_after"], datetime)
    assert summaries["marketaux"]["inserted"] == 3
    event_types = {event["event_type"] for event in pipeline.events}
    assert event_types == {"news_backfill_gap"}
    sources_seen = {event["payload"]["source"] for event in pipeline.events}
    assert "marketaux" in sources_seen
    assert "moneycontrol" in sources_seen


@pytest.mark.asyncio
async def test_backfill_sources_once_no_gap_returns_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path))
    from src.news.backfill import backfill_sources_once
    from src.data.rss_poller import RSSPoller

    fresh_at = datetime.now(UTC) - timedelta(seconds=30)
    upsert_service_heartbeat(
        {
            "service": "news_source:marketaux",
            "status": "ok",
            "last_seen_at": fresh_at,
            "payload": {"check_interval_seconds": 240},
        }
    )

    class FakePipeline:
        def _record_event(self, *args, **kwargs):
            raise AssertionError("should not record events on fresh heartbeats")

    class FakeRSSPoller:
        feeds = RSSPoller.feeds

        async def poll_once(self):
            raise AssertionError("should not poll RSS on fresh heartbeats")

    interval_by_source = {source: 30 for source in RSSPoller.feeds}
    interval_by_source["marketaux"] = 240
    interval_by_source["yfinance"] = 180

    summaries = await backfill_sources_once(
        pipeline=FakePipeline(),
        rss_poller=FakeRSSPoller(),
        marketaux_client=None,
        yfinance_poller=None,
        symbols=["RELIANCE"],
        interval_by_source=interval_by_source,
    )

    assert summaries == {}
