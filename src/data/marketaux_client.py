from __future__ import annotations

from datetime import UTC, datetime
import logging
from typing import Any

import httpx

from src.config import settings
from src.journal.sqlite_store import insert_raw_headlines

LOGGER = logging.getLogger(__name__)


class MarketauxClient:
    endpoint = "https://api.marketaux.com/v1/news/all"

    def __init__(self, *, api_key: str | None = None, http_client: httpx.Client | None = None) -> None:
        self.api_key = api_key if api_key is not None else settings.MARKETAUX_API_KEY
        self._http_client = http_client or httpx.Client(timeout=20.0)
        self._owns_client = http_client is None

    def close(self) -> None:
        if self._owns_client:
            self._http_client.close()

    def fetch_watchlist(
        self,
        symbols: list[str],
        *,
        limit: int = 20,
        raise_on_error: bool = False,
        published_after: datetime | None = None,
    ) -> list[dict[str, str]]:
        if not self.api_key:
            return []

        params: dict[str, Any] = {
            "api_token": self.api_key,
            "symbols": ",".join(symbols),
            "filter_entities": "true",
            "language": "en",
            "limit": limit,
        }
        if published_after is not None:
            params["published_after"] = published_after.astimezone(UTC).strftime("%Y-%m-%dT%H:%M")

        try:
            response = self._http_client.get(
                self.endpoint,
                params=params,
                headers={"Accept": "application/json"},
            )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as error:
            LOGGER.warning("Marketaux fetch failed for %s: %s", ",".join(symbols), error)
            if raise_on_error:
                raise
            return []

        fetched_at = datetime.now(UTC).isoformat()
        headlines: list[dict[str, str]] = []
        for item in payload.get("data", []):
            url = item.get("url")
            if not url:
                continue
            headlines.append(
                {
                    "id": RSSHash.make(url),
                    "source": "marketaux",
                    "url": url,
                    "title": item.get("title", "").strip(),
                    "body": item.get("description"),
                    "fetched_at": fetched_at,
                }
            )
        return headlines

    def ingest_watchlist(
        self,
        symbols: list[str],
        *,
        limit: int = 20,
        raise_on_error: bool = False,
        published_after: datetime | None = None,
    ) -> int:
        return insert_raw_headlines(
            self.fetch_watchlist(
                symbols,
                limit=limit,
                raise_on_error=raise_on_error,
                published_after=published_after,
            )
        )


class RSSHash:
    @staticmethod
    def make(url: str) -> str:
        import hashlib

        return hashlib.sha256(url.encode("utf-8")).hexdigest()
