from __future__ import annotations

from datetime import UTC, datetime
import os
import subprocess
import sys

import pytest

from src.config import settings
from src.journal.sqlite_store import count_rows
from src.signals.fundamentals import fetch as fetch_fundamentals
from src.signals.sentiment import score as sentiment_score
from src.signals.technical import _load_live_candles, score as technical_score
from src.tools.social import google_trends, reddit_sentiment
from src.tools.vision import chart_vision
from src.tools.web import web_search


def _require_settings(*names: str) -> None:
    missing = [name for name in names if not getattr(settings, name)]
    if missing:
        pytest.skip(f"Missing required env vars: {', '.join(missing)}")


@pytest.mark.network
def test_technical_signal_live_smoke() -> None:
    candles = _load_live_candles("RELIANCE", "1d", 120)
    view = technical_score("RELIANCE", candles)

    assert view.symbol == "RELIANCE"
    assert -1.0 <= view.score <= 1.0
    assert view.support <= view.resistance


@pytest.mark.network
def test_fundamentals_live_smoke() -> None:
    _require_settings("UPSTOX_ACCESS_TOKEN")
    view = fetch_fundamentals("RELIANCE")

    assert view.symbol == "RELIANCE"
    assert view.sector
    assert view.day_high >= view.day_low


@pytest.mark.network
def test_sentiment_live_smoke() -> None:
    if count_rows("news_briefs") == 0:
        pytest.skip("No live news briefs available locally yet. Run the news pipeline first.")
    view = sentiment_score("RELIANCE", now=datetime.now(UTC), window_minutes=240)

    assert view.symbol == "RELIANCE"
    assert -1.0 <= view.score <= 1.0


@pytest.mark.network
def test_chart_vision_live_smoke() -> None:
    _require_settings("GOOGLE_API_KEY")
    result = chart_vision("RELIANCE", timeframe="1d")

    assert result.provider == "gemini"
    assert "support" in result.value
    assert "resistance" in result.value


@pytest.mark.network
def test_web_and_social_live_smokes() -> None:
    search_result = web_search("Reliance market news")
    trends_result = google_trends("RELIANCE")
    reddit_result = reddit_sentiment("RELIANCE")

    assert search_result.value["summary"]
    assert search_result.provider in {"google-ai-scraper", "duckduckgo-html"}
    assert trends_result.value["symbol"] == "RELIANCE"
    assert trends_result.provider in {"pytrends", "pytrends-degraded"}
    assert reddit_result.provider in {"praw", "reddit-public-json", "reddit-public-json-cached", "reddit-public-json-rate-limited"}


@pytest.mark.network
def test_tool_smoke_runner_live() -> None:
    completed = subprocess.run(
        [sys.executable, "-m", "src.tools.smoke"],
        cwd="/Users/bala/agentic-trader",
        capture_output=True,
        text=True,
        env=os.environ.copy(),
        check=True,
    )

    assert "FAIL " not in completed.stdout
