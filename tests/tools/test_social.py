from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd
import pytest

from src.config import settings
from src.news import finbert_filter
from src.tools import social


class FakeSubmission:
    def __init__(self, title: str, created_utc: float, selftext: str = "") -> None:
        self.title = title
        self.created_utc = created_utc
        self.selftext = selftext


class FakeSubreddit:
    def __init__(self, submissions):
        self._submissions = submissions

    def top(self, time_filter: str, limit: int):
        return self._submissions


class FakeReddit:
    def __init__(self, mapping):
        self.mapping = mapping

    def subreddit(self, name: str):
        return FakeSubreddit(self.mapping[name])


class FakeTrendReq:
    def build_payload(self, keywords, timeframe: str, geo: str) -> None:
        self.keywords = keywords

    def interest_over_time(self) -> pd.DataFrame:
        return pd.DataFrame({"RELIANCE": [10, 20, 30, 40]})


def test_social_tools_work_with_fake_providers(monkeypatch: pytest.MonkeyPatch) -> None:
    now = datetime.now(UTC)
    fake_reddit = FakeReddit(
        {
            "IndianStockMarket": [FakeSubmission("RELIANCE looks strong", now.timestamp())],
            "StockMarketIndia": [FakeSubmission("RELIANCE upgrade discussion", now.timestamp())],
        }
    )
    monkeypatch.setattr(finbert_filter, "classify", lambda headline: ("pos", 0.8))

    reddit_result = social.reddit_sentiment("RELIANCE", reddit=fake_reddit)
    trends_result = social.google_trends("RELIANCE", trends=FakeTrendReq())

    assert reddit_result.value["sentiment"] == 0.8
    assert reddit_result.value["mentions"] == 2
    assert trends_result.value["slope"] == 7.5


def test_public_reddit_path_uses_cache_and_captures_rate_limits(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "CACHE_DIR", str(tmp_path / "cache"))
    now = datetime.now(UTC).timestamp()

    class FakeResponse:
        status_code = 200
        headers = {"x-ratelimit-remaining": "98.0", "retry-after": None}

        def raise_for_status(self) -> None:
            return None

        def json(self):
            return {
                "data": {
                    "children": [
                        {
                            "data": {
                                "title": "RELIANCE looking strong",
                                "selftext": "",
                                "created_utc": now,
                            }
                        }
                    ]
                }
            }

    monkeypatch.setattr(finbert_filter, "classify", lambda headline: ("pos", 0.8))
    monkeypatch.setattr(social.httpx, "get", lambda *args, **kwargs: FakeResponse())

    first = social.reddit_sentiment("RELIANCE")
    second = social.reddit_sentiment("RELIANCE")

    assert first.provider == "reddit-public-json"
    assert second.provider == "reddit-public-json-cached"
    assert first.value["rate_limit_remaining"] == "98.0"
