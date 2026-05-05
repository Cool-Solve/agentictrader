from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Callable
from datetime import UTC, datetime
import logging
from typing import Any, Literal

import feedparser
import httpx

from src.journal.sqlite_store import insert_raw_headlines

LOGGER = logging.getLogger(__name__)


class RSSPoller:
    feeds = {
        "moneycontrol": "https://www.moneycontrol.com/rss/business.xml",
        "livemint": "https://www.livemint.com/rss/markets",
        "economictimes": "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms",
        "businessline": "https://www.thehindubusinessline.com/markets/feeder/default.rss",
        "ndtv_profit": "https://feeds.feedburner.com/ndtvprofit-latest",
        "business_standard": "https://www.business-standard.com/rss/markets-106.rss",
        "business_standard_stocks": "https://www.business-standard.com/rss/stock-market-news-10618.rss",
        "business_standard_companies": "https://www.business-standard.com/rss/companies-101.rss",
    }

    def __init__(
        self,
        *,
        http_client: httpx.AsyncClient | None = None,
        poll_interval: int | None = None,
        source_status_recorder: Callable[[str, Literal["ok", "degraded", "stopped"], dict[str, Any]], None] | None = None,
    ) -> None:
        self.poll_interval = poll_interval or 30
        self._http_client = http_client or httpx.AsyncClient(timeout=20.0, headers={"User-Agent": "agentic-trader/0.1"})
        self._owns_client = http_client is None
        self._source_status_recorder = source_status_recorder

    async def close(self) -> None:
        if self._owns_client:
            await self._http_client.aclose()

    @staticmethod
    def make_headline_id(url: str) -> str:
        return hashlib.sha256(url.encode("utf-8")).hexdigest()

    def parse_feed_text(self, xml_text: str, source: str) -> list[dict[str, str]]:
        parsed = feedparser.parse(xml_text)
        fetched_at = datetime.now(UTC).isoformat()
        headlines: list[dict[str, str]] = []
        for entry in parsed.entries:
            url = entry.get("link") or entry.get("id")
            if not url:
                continue
            body = entry.get("summary") or entry.get("description")
            headlines.append(
                {
                    "id": self.make_headline_id(url),
                    "source": source,
                    "url": url,
                    "title": entry.get("title", "").strip(),
                    "body": body.strip() if isinstance(body, str) else None,
                    "fetched_at": fetched_at,
                }
            )
        return headlines

    def store_headlines(self, headlines: list[dict[str, str]]) -> int:
        return insert_raw_headlines(headlines)

    def _record_source_status(
        self,
        source: str,
        status: Literal["ok", "degraded", "stopped"],
        payload: dict[str, Any],
    ) -> None:
        if self._source_status_recorder is None:
            return
        self._source_status_recorder(source, status, payload)

    async def fetch_feed(self, source: str, url: str) -> list[dict[str, str]]:
        try:
            response = await self._http_client.get(url, follow_redirects=True)
            response.raise_for_status()
            headlines = self.parse_feed_text(response.text, source)
            self._record_source_status(
                source,
                "ok",
                {
                    "kind": "rss",
                    "feed_url": str(response.url),
                    "headlines_seen": len(headlines),
                    "check_interval_seconds": self.poll_interval,
                },
            )
            if not headlines:
                LOGGER.warning("RSS feed %s returned no parseable entries from %s", source, response.url)
            return headlines
        except httpx.HTTPError as error:
            LOGGER.warning("RSS fetch failed for %s (%s): %s", source, url, error)
            self._record_source_status(
                source,
                "degraded",
                {
                    "kind": "rss",
                    "feed_url": url,
                    "check_interval_seconds": self.poll_interval,
                    "error": str(error),
                },
            )
            return []

    async def poll_once(self) -> int:
        results = await asyncio.gather(
            *(self.fetch_feed(source, url) for source, url in self.feeds.items()),
            return_exceptions=False,
        )
        inserted = 0
        for headlines in results:
            inserted += self.store_headlines(headlines)
        return inserted

    async def run_forever(self) -> None:
        try:
            while True:
                await self.poll_once()
                await asyncio.sleep(self.poll_interval)
        finally:
            await self.close()
