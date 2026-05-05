"""On-resume backfill for the news pipeline.

When the laptop wakes after sleep/shutdown, the RSS / Marketaux / yFinance pollers
would otherwise start at "now" and silently miss anything published during downtime.
This module inspects per-source heartbeats, detects gaps, and triggers a one-shot
backfill for each affected source.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any, TYPE_CHECKING

from src.data.marketaux_client import MarketauxClient
from src.data.rss_poller import RSSPoller
from src.journal.sqlite_store import list_service_heartbeats

if TYPE_CHECKING:
    from src.data.yfinance_news_poller import YFinanceNewsPoller
    from src.news.pipeline import NewsPipeline

LOGGER = logging.getLogger(__name__)

NEWS_SOURCE_PREFIX = "news_source:"
GAP_TRIGGER_MULTIPLIER = 2
MIN_BACKFILL_LOOKBACK = timedelta(minutes=10)
MAX_BACKFILL_LOOKBACK = timedelta(days=7)


def _parse_last_seen(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _load_source_gaps(now: datetime, interval_by_source: dict[str, int]) -> dict[str, timedelta]:
    gaps: dict[str, timedelta] = {}
    for row in list_service_heartbeats():
        service = str(row.get("service") or "")
        if not service.startswith(NEWS_SOURCE_PREFIX):
            continue
        source = service[len(NEWS_SOURCE_PREFIX):]
        interval = interval_by_source.get(source)
        if interval is None:
            continue
        last_seen_at = _parse_last_seen(row.get("last_seen_at"))
        if last_seen_at is None:
            continue
        gap = now - last_seen_at
        if gap >= timedelta(seconds=interval * GAP_TRIGGER_MULTIPLIER):
            gaps[source] = gap
    return gaps


async def backfill_sources_once(
    *,
    pipeline: "NewsPipeline",
    rss_poller: RSSPoller,
    marketaux_client: MarketauxClient,
    yfinance_poller: "YFinanceNewsPoller",
    symbols: list[str],
    interval_by_source: dict[str, int],
    now: datetime | None = None,
) -> dict[str, dict[str, Any]]:
    """Detect per-source heartbeat gaps and run a one-shot catch-up.

    Returns a dict mapping source → {"gap_seconds": float, "inserted": int, ...}.
    Safe to call on cold start — if no heartbeats exist yet, returns empty.
    """
    current = now or datetime.now(UTC)
    gaps = _load_source_gaps(current, interval_by_source)
    if not gaps:
        return {}

    rss_sources = {source for source in gaps if source not in {"marketaux", "yfinance"}}
    summaries: dict[str, dict[str, Any]] = {}

    if rss_sources:
        inserted = await rss_poller.poll_once()
        for source in rss_sources:
            gap = gaps[source]
            summary = {
                "gap_seconds": gap.total_seconds(),
                "inserted_total_rss_batch": inserted,
                "strategy": "rss_poll_once_dedup",
            }
            summaries[source] = summary
            pipeline._record_event(
                "news_backfill_gap",
                level="warning",
                payload={"source": source, **summary},
            )

    if "marketaux" in gaps:
        gap = gaps["marketaux"]
        lookback = max(MIN_BACKFILL_LOOKBACK, min(gap + timedelta(minutes=1), MAX_BACKFILL_LOOKBACK))
        published_after = current - lookback
        inserted = 0
        error: str | None = None
        if marketaux_client.api_key:
            try:
                inserted = marketaux_client.ingest_watchlist(
                    symbols,
                    limit=100,
                    raise_on_error=True,
                    published_after=published_after,
                )
            except Exception as exc:  # noqa: BLE001
                LOGGER.warning("Marketaux backfill failed: %s", exc)
                error = str(exc)
        summary = {
            "gap_seconds": gap.total_seconds(),
            "inserted": inserted,
            "published_after": published_after.isoformat(),
            "strategy": "marketaux_published_after",
        }
        if error:
            summary["error"] = error
        summaries["marketaux"] = summary
        pipeline._record_event(
            "news_backfill_gap",
            level="warning",
            payload={"source": "marketaux", **summary},
        )

    if "yfinance" in gaps:
        gap = gaps["yfinance"]
        inserted = 0
        error: str | None = None
        try:
            inserted = await yfinance_poller.backfill_all_once()
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("yFinance backfill failed: %s", exc)
            error = str(exc)
        summary = {
            "gap_seconds": gap.total_seconds(),
            "inserted": inserted,
            "strategy": "yfinance_full_watchlist",
        }
        if error:
            summary["error"] = error
        summaries["yfinance"] = summary
        pipeline._record_event(
            "news_backfill_gap",
            level="warning",
            payload={"source": "yfinance", **summary},
        )

    LOGGER.info("On-resume news backfill complete: %s", summaries)
    return summaries
