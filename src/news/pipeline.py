from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
from datetime import UTC, datetime
import logging
import time
from typing import Any, Awaitable, Callable, Literal

from pydantic import BaseModel, Field, field_validator
from qdrant_client import QdrantClient
from qdrant_client.http import models as qdrant_models

from src.config import settings
from src.data.marketaux_client import MarketauxClient
from src.data.rss_poller import RSSPoller
from src.journal.sqlite_store import (
    count_rows,
    fetch_pending_headlines,
    insert_news_analysis_run,
    insert_news_brief,
    insert_system_event,
    mark_headline_processed,
    upsert_service_heartbeat,
)
from src.vector_store import deterministic_embedding, ensure_qdrant_collection, get_qdrant_client
from . import finbert_filter, gemini_deep_pass, groq_gate, ollama_triage

LOGGER = logging.getLogger(__name__)
NEWS_SOURCE_SERVICE_PREFIX = "news_source:"


def news_source_service_name(source: str) -> str:
    return f"{NEWS_SOURCE_SERVICE_PREFIX}{source}"


def news_source_kind(source: str) -> str:
    if source in {"marketaux", "yfinance"}:
        return "api"
    return "rss"


def news_source_interval_seconds(source: str) -> int:
    if source == "marketaux":
        return settings.MARKETAUX_POLL_INTERVAL_SECONDS
    if source == "yfinance":
        return settings.YFINANCE_NEWS_POLL_INTERVAL_SECONDS
    return settings.NEWS_POLL_INTERVAL_SECONDS


class RawHeadline(BaseModel):
    id: str
    source: Literal[
        "moneycontrol", "livemint", "marketaux", "economictimes", "businessline",
        "ndtv_profit", "business_standard", "business_standard_stocks", "business_standard_companies",
        "yfinance",
    ]
    url: str
    title: str
    body: str | None = None
    fetched_at: datetime


class NewsBrief(BaseModel):
    headline_id: str
    tickers: list[str] = Field(default_factory=list)
    event_type: Literal["earnings", "guidance", "mna", "regulatory", "macro", "management_change", "product", "legal", "other"]
    direction: Literal["bullish", "bearish", "mixed", "neutral"]
    magnitude: int
    time_sensitivity: Literal["immediate", "intraday", "multi_day", "slow"]
    rationale: str
    counter_considerations: str
    generated_at: datetime

    @field_validator("magnitude")
    @classmethod
    def _validate_magnitude(cls, value: int) -> int:
        if not 1 <= value <= 5:
            raise ValueError("Magnitude must be between 1 and 5.")
        return value


class NewsPipeline:
    def __init__(
        self,
        *,
        watchlist: list[str] | None = None,
        qdrant_client: QdrantClient | None = None,
        materiality_checker: Callable[[RawHeadline, list[str]], Any] | None = None,
        deep_pass_processor: Callable[[RawHeadline], Awaitable[Any]] | None = None,
        embedding_provider: Callable[[str], list[float]] | None = None,
    ) -> None:
        self.watchlist = watchlist or settings.watchlist_symbols
        self.qdrant_client = qdrant_client or get_qdrant_client()
        self.materiality_checker = materiality_checker or finbert_filter.analyze
        self.deep_pass_processor = deep_pass_processor or gemini_deep_pass.process_with_trace
        self.embedding_provider = embedding_provider or self._default_embedding_provider

    def _record_event(
        self,
        event_type: str,
        *,
        level: str = "info",
        symbol: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        insert_system_event(
            {
                "source": "news_pipeline",
                "event_type": event_type,
                "level": level,
                "symbol": symbol,
                "payload": payload or {},
            }
        )

    def _record_heartbeat(self, service: str, *, status: str, payload: dict[str, Any] | None = None) -> None:
        heartbeat_payload = {
            "fresh_for_seconds": max(120, settings.NEWS_POLL_INTERVAL_SECONDS * 2),
            "watchlist_size": len(self.watchlist),
        }
        if payload:
            heartbeat_payload.update(payload)
        upsert_service_heartbeat(
            {
                "service": service,
                "status": status,
                "last_seen_at": datetime.now(UTC),
                "payload": heartbeat_payload,
            }
        )
        self._record_event(
            "heartbeat",
            level="warning" if status != "ok" else "info",
            payload={"service": service, **heartbeat_payload},
        )

    def _record_source_heartbeat(
        self,
        source: str,
        status: Literal["ok", "degraded", "stopped"],
        payload: dict[str, Any] | None = None,
    ) -> None:
        interval_seconds = news_source_interval_seconds(source)
        heartbeat_payload = {
            "fresh_for_seconds": max(120, interval_seconds * 2),
            "source": source,
            "kind": news_source_kind(source),
            "check_interval_seconds": interval_seconds,
            "watchlist_size": len(self.watchlist),
        }
        if payload:
            heartbeat_payload.update(payload)
        service = news_source_service_name(source)
        upsert_service_heartbeat(
            {
                "service": service,
                "status": status,
                "last_seen_at": datetime.now(UTC),
                "payload": heartbeat_payload,
            }
        )
        self._record_event(
            "heartbeat",
            level="warning" if status != "ok" else "info",
            payload={"service": service, **heartbeat_payload},
        )

    def _default_embedding_provider(self, text: str) -> list[float]:
        if not settings.GOOGLE_API_KEY:
            return deterministic_embedding(text)
        from src.llm.clients import get_gemini_pro

        response = get_gemini_pro().models.embed_content(contents=text)
        embeddings = getattr(response, "embeddings", None) or []
        if embeddings:
            values = getattr(embeddings[0], "values", None)
            if values:
                return [float(value) for value in values]
        return deterministic_embedding(text)

    def _brief_to_text(self, brief: NewsBrief) -> str:
        tickers = ", ".join(brief.tickers) or "none"
        return (
            f"headline_id={brief.headline_id}\n"
            f"tickers={tickers}\n"
            f"event_type={brief.event_type}\n"
            f"direction={brief.direction}\n"
            f"magnitude={brief.magnitude}\n"
            f"time_sensitivity={brief.time_sensitivity}\n"
            f"rationale={brief.rationale}\n"
            f"counter_considerations={brief.counter_considerations}"
        )

    def _upsert_vector(self, brief: NewsBrief) -> None:
        vector = self.embedding_provider(self._brief_to_text(brief))
        ensure_qdrant_collection(self.qdrant_client, settings.QDRANT_COLLECTION_NEWS, len(vector))
        point_id = int(hashlib.sha256(brief.headline_id.encode("utf-8")).hexdigest()[:16], 16)
        self.qdrant_client.upsert(
            collection_name=settings.QDRANT_COLLECTION_NEWS,
            points=[
                qdrant_models.PointStruct(
                    id=point_id,
                    vector=vector,
                    payload=brief.model_dump(mode="json"),
                )
            ],
        )

    def _coerce_materiality(self, result: Any) -> finbert_filter.MaterialityDecision:
        if isinstance(result, finbert_filter.MaterialityDecision):
            return result
        if isinstance(result, bool):
            return finbert_filter.MaterialityDecision(
                label="neu",
                signed_score=0.0,
                mentions_watchlist=result,
                matched_symbols=[],
                accepted=result,
                classifier="custom",
            )
        return finbert_filter.MaterialityDecision.model_validate(result)

    def _coerce_deep_pass_result(self, result: Any) -> tuple[NewsBrief, dict[str, Any]]:
        def normalize_brief(value: Any) -> NewsBrief:
            if isinstance(value, NewsBrief):
                return value
            if hasattr(value, "model_dump"):
                return NewsBrief.model_validate(value.model_dump(mode="json"))
            return NewsBrief.model_validate(value)

        if isinstance(result, tuple) and len(result) == 2:
            brief, trace = result
            trace_payload = trace.model_dump(mode="json") if hasattr(trace, "model_dump") else dict(trace)
            return normalize_brief(brief), trace_payload
        return normalize_brief(result), {"provider": "custom", "model": "custom", "status": "accepted"}

    # ------------------------------------------------------------------
    # Batch triage (Ollama or regex fallback)
    # ------------------------------------------------------------------

    async def _run_batch_triage(
        self, headlines: list[RawHeadline],
    ) -> dict[str, ollama_triage.TriageResult]:
        """Triage a batch of headlines via Ollama (or fallback).

        Returns a map of headline_id -> TriageResult.
        """
        started = time.perf_counter()
        model_used = settings.OLLAMA_TRIAGE_MODEL
        try:
            results = await ollama_triage.batch_triage(headlines, self.watchlist)
        except Exception as error:
            LOGGER.warning("Ollama batch triage failed, falling back to regex: %s", error)
            results = ollama_triage.fallback_triage(headlines, self.watchlist)
            model_used = "regex_fallback"

        elapsed_ms = (time.perf_counter() - started) * 1000
        per_headline_ms = elapsed_ms / len(headlines) if headlines else 0

        # Record an analysis run for each headline
        for headline, result in zip(headlines, results):
            insert_news_analysis_run(
                {
                    "headline_id": headline.id,
                    "stage": "ollama_triage",
                    "model": model_used,
                    "status": "accepted" if result.relevance != "irrelevant" and result.symbols else "rejected",
                    "created_at": datetime.now(UTC),
                    "latency_ms": round(per_headline_ms, 2),
                    "input_payload": {"title": headline.title, "source": headline.source},
                    "output_payload": result.model_dump(mode="json"),
                }
            )

        self._record_heartbeat(
            "news_poller",
            status="ok",
            payload={
                "stage": "ollama_triage",
                "model": model_used,
                "batch_size": len(headlines),
                "accepted": sum(1 for r in results if r.relevance != "irrelevant" and r.symbols),
                "rejected": sum(1 for r in results if r.relevance == "irrelevant" or not r.symbols),
                "total_ms": round(elapsed_ms, 0),
            },
        )

        return {r.headline_id: r for r in results}

    # ------------------------------------------------------------------
    # Article scraping helper
    # ------------------------------------------------------------------

    async def _scrape_article(self, headline: RawHeadline) -> str | None:
        from src.news.article_scraper import fetch_article_text

        try:
            article_text = await fetch_article_text(headline.url)
            if article_text:
                LOGGER.info("Scraped %d chars for %s", len(article_text), headline.id[:16])
            return article_text
        except Exception:
            LOGGER.debug("Article scrape failed for %s, proceeding with headline only", headline.id[:16])
            return None

    # ------------------------------------------------------------------
    # Groq gate (primary — fast, cheap)
    # ------------------------------------------------------------------

    async def _run_groq_gate(
        self, headline: RawHeadline, article_text: str | None,
    ) -> NewsBrief | None:
        """Try the Groq gate. Returns a NewsBrief on success, None on failure."""
        if not settings.GROQ_GATE_ENABLED:
            return None

        started = time.perf_counter()
        try:
            brief, trace = await groq_gate.process_with_trace(headline, article_text=article_text)
        except Exception as error:
            LOGGER.warning("Groq gate failed for %s, falling back to Gemini: %s", headline.id, error)
            insert_news_analysis_run(
                {
                    "headline_id": headline.id,
                    "stage": "groq_gate",
                    "model": settings.GROQ_GATE_MODEL,
                    "status": "error",
                    "created_at": datetime.now(UTC),
                    "latency_ms": round((time.perf_counter() - started) * 1000, 6),
                    "input_payload": {"title": headline.title, "source": headline.source},
                    "output_payload": {"error": str(error)},
                }
            )
            self._record_heartbeat(
                "groq_gate_worker", status="degraded",
                payload={"headline_id": headline.id, "error": str(error)},
            )
            return None

        trace_payload = trace.model_dump(mode="json")
        insert_news_analysis_run(
            {
                "headline_id": headline.id,
                "stage": "groq_gate",
                "model": trace.model,
                "status": trace.status,
                "created_at": datetime.now(UTC),
                "latency_ms": trace.latency_ms,
                "input_payload": headline.model_dump(mode="json"),
                "output_payload": {
                    "trace": trace_payload,
                    "brief": brief.model_dump(mode="json"),
                },
            }
        )
        self._record_heartbeat(
            "groq_gate_worker", status="ok",
            payload={"headline_id": headline.id, "model": trace.model, "brief_id": brief.headline_id},
        )
        return brief

    # ------------------------------------------------------------------
    # Deep pass (per-headline: Groq gate → Gemini fallback)
    # ------------------------------------------------------------------

    async def _run_deep_pass(self, headline: RawHeadline) -> NewsBrief | None:
        """Scrape article, try Groq gate, fall back to Gemini deep pass."""
        article_text = await self._scrape_article(headline)

        # Phase A: Groq gate (primary — fast, cheap)
        groq_brief = await self._run_groq_gate(headline, article_text)
        if groq_brief is not None:
            insert_news_brief(groq_brief.model_dump(mode="json"))
            self._upsert_vector(groq_brief)
            mark_headline_processed(headline.id)
            self._record_heartbeat(
                "deep_pass_worker", status="ok",
                payload={"headline_id": headline.id, "provider": "groq", "brief_id": groq_brief.headline_id},
            )
            return groq_brief

        # Phase B: Gemini deep pass (fallback — only runs when Groq gate fails)
        deep_pass_started = time.perf_counter()
        try:
            try:
                deep_pass_result = await self.deep_pass_processor(headline, article_text=article_text)
            except TypeError:
                deep_pass_result = await self.deep_pass_processor(headline)
            brief, trace_payload = self._coerce_deep_pass_result(deep_pass_result)
        except Exception as error:
            insert_news_analysis_run(
                {
                    "headline_id": headline.id,
                    "stage": "gemini_deep_pass",
                    "model": "error",
                    "status": "error",
                    "created_at": datetime.now(UTC),
                    "latency_ms": round((time.perf_counter() - deep_pass_started) * 1000, 6),
                    "input_payload": headline.model_dump(mode="json"),
                    "output_payload": {"error": str(error)},
                }
            )
            self._record_event(
                "error",
                level="error",
                payload={"stage": "gemini_deep_pass", "headline_id": headline.id, "error": str(error)},
            )
            self._record_heartbeat("deep_pass_worker", status="degraded", payload={"headline_id": headline.id, "error": str(error)})
            raise

        insert_news_analysis_run(
            {
                "headline_id": headline.id,
                "stage": "gemini_deep_pass",
                "model": str(trace_payload.get("model") or trace_payload.get("provider") or "custom"),
                "status": str(trace_payload.get("status") or "accepted"),
                "created_at": datetime.now(UTC),
                "latency_ms": float(trace_payload.get("latency_ms") or round((time.perf_counter() - deep_pass_started) * 1000, 6)),
                "input_payload": headline.model_dump(mode="json"),
                "output_payload": {
                    "trace": trace_payload,
                    "brief": brief.model_dump(mode="json"),
                },
            }
        )
        provider_name = str(trace_payload.get("provider") or "")
        if provider_name == "heuristic":
            self._record_event(
                "fallback",
                level="warning",
                payload={"headline_id": headline.id, "provider": provider_name, "trace": trace_payload},
            )
        insert_news_brief(brief.model_dump(mode="json"))
        self._upsert_vector(brief)
        mark_headline_processed(headline.id)
        self._record_heartbeat(
            "deep_pass_worker",
            status="ok",
            payload={"headline_id": headline.id, "provider": provider_name or "custom", "brief_id": brief.headline_id},
        )
        return brief

    # ------------------------------------------------------------------
    # Public entry points
    # ------------------------------------------------------------------

    async def process_one(self, headline: RawHeadline) -> NewsBrief | None:
        """Process a single headline through triage + deep pass."""
        triage_map = await self._run_batch_triage([headline])
        triage = triage_map.get(headline.id)

        if not triage or triage.relevance == "irrelevant" or not triage.symbols:
            mark_headline_processed(headline.id)
            return None

        try:
            return await self._run_deep_pass(headline)
        except Exception:
            LOGGER.exception("Deep pass failed for headline %s", headline.id)
            mark_headline_processed(headline.id)
            return None

    async def drain_pending(self, limit: int = 50) -> list[NewsBrief]:
        """Batch-triage all pending headlines, then deep-pass accepted ones."""
        pending = [RawHeadline.model_validate(row) for row in fetch_pending_headlines(limit=limit)]
        if not pending:
            return []

        # Phase 1: Batch triage — extract symbols, classify relevance
        triage_map = await self._run_batch_triage(pending)

        # Phase 2: Filter — reject irrelevant, keep accepted
        accepted: list[RawHeadline] = []
        for headline in pending:
            triage = triage_map.get(headline.id)
            if triage and triage.relevance != "irrelevant" and triage.symbols:
                accepted.append(headline)
            else:
                mark_headline_processed(headline.id)

        LOGGER.info(
            "Triage: %d pending -> %d accepted, %d rejected",
            len(pending), len(accepted), len(pending) - len(accepted),
        )

        # Phase 3: Run deep pass on accepted headlines
        briefs: list[NewsBrief] = []
        for headline in accepted:
            try:
                brief = await self._run_deep_pass(headline)
                if brief is not None:
                    briefs.append(brief)
            except Exception:
                LOGGER.exception("Deep pass failed for headline %s, skipping", headline.id)
                mark_headline_processed(headline.id)

        return briefs

async def process_one(headline: RawHeadline) -> NewsBrief | None:
    return await NewsPipeline().process_one(headline)


def _poll_due(*, last_polled_at: datetime | None, now: datetime, interval_seconds: int) -> bool:
    if last_polled_at is None:
        return True
    return (now - last_polled_at).total_seconds() >= interval_seconds


async def run_forever(*, once: bool = False, symbols: list[str] | None = None) -> list[NewsBrief]:
    from src.data.yfinance_news_poller import YFinanceNewsPoller
    from src.news.backfill import backfill_sources_once

    symbols = symbols or settings.watchlist_symbols
    pipeline = NewsPipeline()
    rss_poller = RSSPoller(
        poll_interval=settings.NEWS_POLL_INTERVAL_SECONDS,
        source_status_recorder=pipeline._record_source_heartbeat,
    )
    marketaux_client = MarketauxClient()
    yfinance_poller = YFinanceNewsPoller(
        watchlist=symbols,
        poll_interval=settings.YFINANCE_NEWS_POLL_INTERVAL_SECONDS,
        batch_size=settings.YFINANCE_NEWS_BATCH_SIZE,
        source_status_recorder=pipeline._record_source_heartbeat,
    )
    last_marketaux_poll: datetime | None = None
    last_yfinance_poll: datetime | None = None

    interval_by_source = {source: settings.NEWS_POLL_INTERVAL_SECONDS for source in rss_poller.feeds}
    interval_by_source["marketaux"] = settings.MARKETAUX_POLL_INTERVAL_SECONDS
    interval_by_source["yfinance"] = settings.YFINANCE_NEWS_POLL_INTERVAL_SECONDS

    if not once:
        try:
            await backfill_sources_once(
                pipeline=pipeline,
                rss_poller=rss_poller,
                marketaux_client=marketaux_client,
                yfinance_poller=yfinance_poller,
                symbols=symbols,
                interval_by_source=interval_by_source,
            )
        except Exception:
            LOGGER.exception("On-resume news backfill failed; continuing with live polling.")

    try:
        while True:
            polled = await rss_poller.poll_once()
            pipeline._record_heartbeat("news_poller", status="ok", payload={"polled": polled, "symbols": symbols})
            now = datetime.now(UTC)

            # Marketaux (API key required)
            if _poll_due(last_polled_at=last_marketaux_poll, now=now, interval_seconds=settings.MARKETAUX_POLL_INTERVAL_SECONDS):
                if not marketaux_client.api_key:
                    pipeline._record_source_heartbeat(
                        "marketaux",
                        status="stopped",
                        payload={"message": "MARKETAUX_API_KEY not configured."},
                    )
                else:
                    try:
                        inserted = marketaux_client.ingest_watchlist(symbols, raise_on_error=True)
                        pipeline._record_source_heartbeat(
                            "marketaux",
                            status="ok",
                            payload={"headlines_inserted": inserted, "symbols": symbols},
                        )
                        pipeline._record_heartbeat(
                            "news_poller",
                            status="ok",
                            payload={"marketaux_inserted": inserted, "marketaux_polled_at": now.isoformat()},
                        )
                    except Exception as error:
                        LOGGER.warning("Marketaux ingest failed for %s: %s", ",".join(symbols), error)
                        pipeline._record_event(
                            "fallback",
                            level="warning",
                            payload={"provider": "marketaux", "symbols": symbols, "error": str(error)},
                        )
                        pipeline._record_source_heartbeat(
                            "marketaux",
                            status="degraded",
                            payload={"symbols": symbols, "error": str(error)},
                        )
                        pipeline._record_heartbeat(
                            "news_poller",
                            status="degraded",
                            payload={"provider": "marketaux", "error": str(error), "marketaux_polled_at": now.isoformat()},
                        )
                last_marketaux_poll = now

            # yfinance per-ticker (free, no key)
            if _poll_due(last_polled_at=last_yfinance_poll, now=now, interval_seconds=settings.YFINANCE_NEWS_POLL_INTERVAL_SECONDS):
                try:
                    yf_inserted = await yfinance_poller.poll_once()
                    pipeline._record_heartbeat(
                        "news_poller",
                        status="ok",
                        payload={"yfinance_inserted": yf_inserted, "yfinance_polled_at": now.isoformat()},
                    )
                except Exception as error:
                    LOGGER.warning("yfinance news poll failed: %s", error)
                    pipeline._record_source_heartbeat(
                        "yfinance",
                        "degraded",
                        {"error": str(error)},
                    )
                last_yfinance_poll = now

            briefs = await pipeline.drain_pending()
            pipeline._record_heartbeat("deep_pass_worker", status="ok", payload={"briefs_generated": len(briefs), "symbols": symbols})
            if once:
                return briefs
            await asyncio.sleep(settings.NEWS_POLL_INTERVAL_SECONDS)
    finally:
        await rss_poller.close()
        marketaux_client.close()
        await yfinance_poller.close()


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the news ingestion pipeline.")
    parser.add_argument("--once", action="store_true", help="Poll feeds once and exit.")
    parser.add_argument("--symbol", action="append", default=[], help="Ticker symbol to prioritise.")
    return parser.parse_args()


async def _main() -> None:
    args = _parse_args()
    symbols = args.symbol or settings.watchlist_symbols
    briefs = await run_forever(once=args.once, symbols=symbols)
    for brief in briefs:
        print(brief.model_dump_json(indent=2))
    if args.once and not briefs:
        print(json.dumps({"message": "No material briefs were generated.", "news_briefs": count_rows("news_briefs")}))


if __name__ == "__main__":
    asyncio.run(_main())
