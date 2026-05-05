from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Callable
from datetime import UTC, datetime
import logging
from typing import Any, Literal

from src.journal.sqlite_store import insert_raw_headlines

LOGGER = logging.getLogger(__name__)


def _fetch_ticker_news(symbol: str) -> list[dict[str, Any]]:
    """Synchronous yfinance call — run via asyncio.to_thread()."""
    import yfinance as yf

    try:
        ticker = yf.Ticker(f"{symbol}.NS")
        return ticker.news or []
    except Exception as error:
        LOGGER.warning("yfinance news fetch failed for %s: %s", symbol, error)
        return []


def _extract_headline(item: dict[str, Any]) -> dict[str, str] | None:
    """Map a yfinance news item to the standard headline dict."""
    content = item.get("content") or item
    link = (
        content.get("clickThroughUrl")
        or content.get("canonicalUrl")
        or item.get("link")
        or item.get("url")
    )
    if isinstance(link, dict):
        link = link.get("url")
    if not link:
        return None
    title = content.get("title") or item.get("title") or ""
    summary = content.get("summary") or item.get("summary") or ""
    publisher = content.get("publisher") or item.get("publisher") or ""
    body = f"{summary} ({publisher})" if publisher else summary
    return {
        "id": hashlib.sha256(link.encode("utf-8")).hexdigest(),
        "source": "yfinance",
        "url": link,
        "title": title.strip(),
        "body": body.strip() or None,
        "fetched_at": datetime.now(UTC).isoformat(),
    }


class YFinanceNewsPoller:
    """Polls yfinance ticker.news for per-ticker headlines using round-robin rotation."""

    def __init__(
        self,
        *,
        watchlist: list[str],
        poll_interval: int = 180,
        batch_size: int = 5,
        source_status_recorder: Callable[[str, Literal["ok", "degraded", "stopped"], dict[str, Any]], None] | None = None,
    ) -> None:
        self.watchlist = list(watchlist)
        self.poll_interval = poll_interval
        self.batch_size = batch_size
        self._source_status_recorder = source_status_recorder
        self._next_index = 0

    async def close(self) -> None:
        pass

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

    def _record_status(self, status: Literal["ok", "degraded", "stopped"], payload: dict[str, Any]) -> None:
        if self._source_status_recorder:
            self._source_status_recorder("yfinance", status, payload)

    async def poll_once(self) -> int:
        batch = self._current_batch()
        if not batch:
            return 0
        all_headlines: list[dict[str, str]] = []
        for symbol in batch:
            items = await asyncio.to_thread(_fetch_ticker_news, symbol)
            for item in items:
                headline = _extract_headline(item)
                if headline:
                    all_headlines.append(headline)
            await asyncio.sleep(0.5)
        self._advance()
        inserted = insert_raw_headlines(all_headlines)
        self._record_status(
            "ok",
            {
                "kind": "api",
                "batch": batch,
                "headlines_seen": len(all_headlines),
                "inserted": inserted,
                "check_interval_seconds": self.poll_interval,
            },
        )
        return inserted

    async def backfill_all_once(self) -> int:
        """Pull the full watchlist in one pass; intended for on-resume catch-up.

        Ignores batch rotation. `insert_raw_headlines` dedupes by URL, so overlap
        with subsequent `poll_once()` cycles is harmless.
        """
        if not self.watchlist:
            return 0
        all_headlines: list[dict[str, str]] = []
        for symbol in self.watchlist:
            items = await asyncio.to_thread(_fetch_ticker_news, symbol)
            for item in items:
                headline = _extract_headline(item)
                if headline:
                    all_headlines.append(headline)
            await asyncio.sleep(0.5)
        inserted = insert_raw_headlines(all_headlines)
        self._record_status(
            "ok",
            {
                "kind": "api",
                "mode": "backfill_full",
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
