from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Callable
from datetime import UTC, datetime
import logging
from typing import Any, Literal
from urllib.parse import quote_plus

import feedparser
import httpx

from src.journal.sqlite_store import insert_raw_headlines

LOGGER = logging.getLogger(__name__)

_URL_TEMPLATE = "https://news.google.com/rss/search?q={query}&hl=en-IN&gl=IN&ceid=IN:en"


class GoogleNewsTickerPoller:
    """Polls Google News RSS for per-ticker headlines using round-robin rotation."""

    def __init__(
        self,
        *,
        watchlist: list[str],
        poll_interval: int = 120,
        batch_size: int = 5,
        http_client: httpx.AsyncClient | None = None,
        source_status_recorder: Callable[[str, Literal["ok", "degraded", "stopped"], dict[str, Any]], None] | None = None,
    ) -> None:
        self.watchlist = list(watchlist)
        self.poll_interval = poll_interval
        self.batch_size = batch_size
        self._http_client = http_client or httpx.AsyncClient(timeout=20.0, headers={"User-Agent": "agentic-trader/0.1"})
        self._owns_client = http_client is None
        self._source_status_recorder = source_status_recorder
        self._next_index = 0

    async def close(self) -> None:
        if self._owns_client:
            await self._http_client.aclose()

    def _current_batch(self) -> list[str]:
        if not self.watchlist:
            return []
        batch: list[str] = []
        for i in range(self.batch_size):
            idx = (self._next_index + i) % len(self.watchlist)
            batch.append(self.watchlist[idx])
        return batch

    def _advance(self) -> None:
        if self.watchlist:
            self._next_index = (self._next_index + self.batch_size) % len(self.watchlist)

    @staticmethod
    def _make_url(symbol: str) -> str:
        query = quote_plus(f"{symbol} NSE stock")
        return _URL_TEMPLATE.format(query=query)

    @staticmethod
    def _make_headline_id(url: str) -> str:
        return hashlib.sha256(url.encode("utf-8")).hexdigest()

    def _parse_feed(self, xml_text: str) -> list[dict[str, str]]:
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
                    "id": self._make_headline_id(url),
                    "source": "googlenews_ticker",
                    "url": url,
                    "title": entry.get("title", "").strip(),
                    "body": body.strip() if isinstance(body, str) else None,
                    "fetched_at": fetched_at,
                }
            )
        return headlines

    async def _fetch_ticker(self, symbol: str) -> list[dict[str, str]]:
        url = self._make_url(symbol)
        try:
            response = await self._http_client.get(url, follow_redirects=True)
            response.raise_for_status()
            return self._parse_feed(response.text)
        except httpx.HTTPError as error:
            LOGGER.warning("Google News ticker fetch failed for %s: %s", symbol, error)
            return []

    def _record_status(self, status: Literal["ok", "degraded", "stopped"], payload: dict[str, Any]) -> None:
        if self._source_status_recorder:
            self._source_status_recorder("googlenews_ticker", status, payload)

    async def poll_once(self) -> int:
        batch = self._current_batch()
        if not batch:
            return 0
        all_headlines: list[dict[str, str]] = []
        for symbol in batch:
            headlines = await self._fetch_ticker(symbol)
            all_headlines.extend(headlines)
        self._advance()
        inserted = insert_raw_headlines(all_headlines)
        self._record_status(
            "ok",
            {
                "kind": "rss",
                "batch": batch,
                "headlines_seen": len(all_headlines),
                "inserted": inserted,
                "check_interval_seconds": self.poll_interval,
            },
        )
        return inserted

    async def run_forever(self) -> None:
        try:
            while True:
                await self.poll_once()
                await asyncio.sleep(self.poll_interval)
        finally:
            await self.close()
