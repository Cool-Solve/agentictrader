"""Fetch and extract article text from news URLs.

Used between Ollama triage and Gemini deep pass to give the LLM
the full article content instead of just the headline + RSS snippet.
"""

from __future__ import annotations

import asyncio
import logging
import time

import trafilatura

LOGGER = logging.getLogger(__name__)

_MAX_ARTICLE_CHARS = 4000

async def fetch_article_text(url: str) -> str | None:
    """Fetch a URL and extract the main article text.

    Uses trafilatura's built-in fetcher which handles User-Agent rotation
    and common anti-bot measures better than raw httpx.

    Returns the extracted text (truncated to ~4000 chars) or None on failure.
    """
    if not url:
        return None

    started = time.perf_counter()
    try:
        # trafilatura.fetch_url is synchronous — run in thread
        html = await asyncio.to_thread(trafilatura.fetch_url, url)
        if not html:
            return None

        text = await asyncio.to_thread(
            trafilatura.extract,
            html,
            include_comments=False,
            include_tables=False,
        )
        if not text or len(text) < 50:
            return None

        elapsed_ms = (time.perf_counter() - started) * 1000
        truncated = text[:_MAX_ARTICLE_CHARS]
        LOGGER.debug("Scraped %d chars from %s in %.0fms", len(truncated), url[:60], elapsed_ms)
        return truncated
    except Exception:
        LOGGER.debug("Failed to scrape article from %s", url[:80], exc_info=True)
        return None
