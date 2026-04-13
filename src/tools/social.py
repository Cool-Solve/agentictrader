from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
from typing import Any

import httpx
import praw
from pytrends.request import TrendReq

from src.config import settings
from src.news import finbert_filter

from .base import ToolRegistry, ToolResult

PUBLIC_REDDIT_TTL_SECONDS = 300


@dataclass
class _Headline:
    title: str
    body: str | None = None


def _reddit_client() -> praw.Reddit:
    if not settings.REDDIT_CLIENT_ID or not settings.REDDIT_CLIENT_SECRET:
        raise RuntimeError("Reddit credentials are not configured.")
    return praw.Reddit(
        client_id=settings.REDDIT_CLIENT_ID,
        client_secret=settings.REDDIT_CLIENT_SECRET,
        user_agent=settings.REDDIT_USER_AGENT,
    )


def _reddit_cache_path(subreddit_name: str) -> Path:
    return settings.cache_dir_path / "social" / f"reddit_{subreddit_name.lower()}.json"


def _read_public_reddit_cache(subreddit_name: str) -> dict[str, Any] | None:
    path = _reddit_cache_path(subreddit_name)
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text())
    except json.JSONDecodeError:
        return None
    fetched_at = datetime.fromisoformat(str(payload.get("fetched_at", "")).replace("Z", "+00:00"))
    if (datetime.now(UTC) - fetched_at).total_seconds() > PUBLIC_REDDIT_TTL_SECONDS:
        return None
    return payload


def _write_public_reddit_cache(subreddit_name: str, payload: dict[str, Any]) -> None:
    path = _reddit_cache_path(subreddit_name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, default=str))


def _public_reddit_posts(subreddit_name: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    cached = _read_public_reddit_cache(subreddit_name)
    if cached is not None:
        return list(cached.get("posts", [])), {
            "provider": "reddit-public-json-cached",
            "rate_limit_remaining": cached.get("rate_limit_remaining"),
            "retry_after": cached.get("retry_after"),
        }
    response = httpx.get(
        f"https://www.reddit.com/r/{subreddit_name}/top.json",
        params={"t": "day", "limit": 10},
        headers={"User-Agent": settings.REDDIT_USER_AGENT},
        timeout=20.0,
    )
    if response.status_code == 429:
        cached = _read_public_reddit_cache(subreddit_name)
        if cached is not None:
            return list(cached.get("posts", [])), {
                "provider": "reddit-public-json-rate-limited",
                "rate_limit_remaining": cached.get("rate_limit_remaining"),
                "retry_after": response.headers.get("retry-after"),
            }
    response.raise_for_status()
    rate_limit_remaining = response.headers.get("x-ratelimit-remaining")
    retry_after = response.headers.get("retry-after")
    children = response.json().get("data", {}).get("children", [])
    posts = [child.get("data", {}) for child in children]
    _write_public_reddit_cache(
        subreddit_name,
        {
            "fetched_at": datetime.now(UTC).isoformat(),
            "posts": posts,
            "rate_limit_remaining": rate_limit_remaining,
            "retry_after": retry_after,
        },
    )
    return posts, {
        "provider": "reddit-public-json",
        "rate_limit_remaining": rate_limit_remaining,
        "retry_after": retry_after,
    }


def reddit_sentiment(symbol: str, *, reddit: praw.Reddit | None = None) -> ToolResult:
    subreddits = ["IndianStockMarket", "StockMarketIndia"]
    cutoff = datetime.now(UTC) - timedelta(days=1)
    scores: list[float] = []
    evidence: list[str] = []
    provider = "praw" if reddit is not None or (settings.REDDIT_CLIENT_ID and settings.REDDIT_CLIENT_SECRET) else "reddit-public-json"
    rate_limit_remaining: str | None = None
    retry_after: str | None = None
    reddit = reddit or (_reddit_client() if provider == "praw" else None)
    for subreddit_name in subreddits:
        if reddit is not None:
            submissions = subreddit = reddit.subreddit(subreddit_name)
            items = subreddit.top(time_filter="day", limit=10)
            normalized = [
                {
                    "title": submission.title,
                    "body": submission.selftext or "",
                    "created_utc": float(submission.created_utc),
                }
                for submission in items
            ]
        else:
            normalized, public_meta = _public_reddit_posts(subreddit_name)
            provider = str(public_meta.get("provider") or provider)
            rate_limit_remaining = public_meta.get("rate_limit_remaining")
            retry_after = public_meta.get("retry_after")
        for submission in normalized:
            created_at = datetime.fromtimestamp(float(submission["created_utc"]), UTC)
            if created_at < cutoff:
                continue
            title = str(submission["title"])
            body = str(submission.get("body") or submission.get("selftext") or "")
            text = f"{title} {body}"
            if symbol.upper() not in text.upper():
                continue
            label, signed_score = finbert_filter.classify(_Headline(title=title, body=body))
            if label != "neu":
                scores.append(float(signed_score))
            evidence.append(title)
    sentiment = round(sum(scores) / len(scores), 6) if scores else 0.0
    return ToolResult(
        name="reddit_sentiment",
        value={
            "symbol": symbol.upper(),
            "sentiment": sentiment,
            "mentions": len(evidence),
            "rate_limit_remaining": rate_limit_remaining,
            "retry_after": retry_after,
        },
        evidence=evidence[:5],
        timestamp=datetime.now(UTC),
        fresh_for_seconds=900,
        provider=provider,
    )


def google_trends(symbol: str, *, trends: TrendReq | None = None) -> ToolResult:
    keyword = symbol.split("|")[-1].upper()
    provider = "pytrends"
    try:
        trends = trends or TrendReq(hl="en-US", tz=330)
        trends.build_payload([keyword], timeframe="today 1-m", geo="IN")
        frame = trends.interest_over_time()
        if frame.empty:
            values = []
        else:
            series = frame[keyword].astype(int)
            values = series.tail(30).tolist()
    except Exception as error:
        values = []
        provider = "pytrends-degraded"
    slope = round((values[-1] - values[0]) / len(values), 6) if len(values) >= 2 else 0.0
    return ToolResult(
        name="google_trends",
        value={"symbol": keyword, "values": values, "slope": slope},
        evidence=[f"Google Trends 30d trajectory for {keyword}"],
        timestamp=datetime.now(UTC),
        fresh_for_seconds=900,
        provider=provider,
    )


def register_tools(registry: ToolRegistry) -> None:
    registry.register("reddit_sentiment", reddit_sentiment, {"social"})
    registry.register("google_trends", google_trends, {"social"})
