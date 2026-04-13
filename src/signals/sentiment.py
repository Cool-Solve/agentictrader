from __future__ import annotations

import argparse
from datetime import UTC, datetime, timedelta
import math

from src.journal.sqlite_store import fetch_news_briefs

from .base import SentimentView

DIRECTION_FACTORS = {
    "bullish": 1.0,
    "bearish": -1.0,
    # The stored NewsBrief schema does not carry a directional tilt for mixed items.
    "mixed": 0.0,
    "neutral": 0.0,
}


def score(symbol: str, now: datetime, window_minutes: int = 60) -> SentimentView:
    window_start = now - timedelta(minutes=window_minutes)
    briefs = fetch_news_briefs(symbol=symbol, start_at=window_start, end_at=now)
    total_weight = 0.0
    signed_weight = 0.0
    event_weights: dict[str, float] = {}
    most_recent_brief_id: str | None = None
    most_recent_generated_at: datetime | None = None
    max_magnitude = 0

    for brief in briefs:
        generated_at = datetime.fromisoformat(str(brief["generated_at"]).replace("Z", "+00:00"))
        age_minutes = max(0.0, (now - generated_at).total_seconds() / 60)
        weight = float(brief["magnitude"]) * math.exp(-age_minutes / 30.0)
        factor = DIRECTION_FACTORS.get(str(brief["direction"]), 0.0)

        total_weight += weight
        signed_weight += factor * weight
        event_weights[str(brief["event_type"])] = event_weights.get(str(brief["event_type"]), 0.0) + weight
        max_magnitude = max(max_magnitude, int(brief["magnitude"]))

        if most_recent_generated_at is None or generated_at > most_recent_generated_at:
            most_recent_generated_at = generated_at
            most_recent_brief_id = str(brief["headline_id"])

    weighted_direction = signed_weight / total_weight if total_weight else 0.0
    dominant_event_type = max(event_weights, key=event_weights.get) if event_weights else None

    return SentimentView(
        symbol=symbol.upper(),
        generated_at=now.astimezone(UTC),
        window_minutes=window_minutes,
        n_briefs=len(briefs),
        weighted_direction=round(max(-1.0, min(1.0, weighted_direction)), 6),
        dominant_event_type=dominant_event_type,
        max_magnitude=max_magnitude,
        most_recent_brief_id=most_recent_brief_id,
        score=round(max(-1.0, min(1.0, weighted_direction)), 6),
    )


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Compute sentiment view from stored news briefs.")
    parser.add_argument("--symbol", required=True, help="Ticker symbol to score.")
    parser.add_argument("--window-minutes", type=int, default=60, help="Lookback window in minutes.")
    return parser.parse_args()


def _main() -> None:
    args = _parse_args()
    view = score(args.symbol, now=datetime.now(UTC), window_minutes=args.window_minutes)
    print(view.model_dump_json(indent=2))


if __name__ == "__main__":
    _main()
