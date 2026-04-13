from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class View(BaseModel):
    symbol: str
    generated_at: datetime


class TechnicalView(View):
    rsi_14: float
    macd_state: Literal["bull_cross", "bear_cross", "neutral"]
    macd_cross_age_min: int | None = None
    vwap_status: Literal["above", "below", "at"]
    ema_stack: Literal["bullish", "bearish", "mixed"]
    atr_14: float
    support: float
    resistance: float
    score: float = Field(ge=-1.0, le=1.0)


class SentimentView(View):
    window_minutes: int
    n_briefs: int
    weighted_direction: float = Field(ge=-1.0, le=1.0)
    dominant_event_type: str | None = None
    max_magnitude: int = 0
    most_recent_brief_id: str | None = None
    score: float = Field(ge=-1.0, le=1.0)


class FundamentalsView(View):
    market_cap: float
    sector: str
    day_high: float
    day_low: float
    day_change_pct: float
