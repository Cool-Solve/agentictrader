# Phase 02 — Signal Workers

## Goal
Transform raw candles + raw news briefs (from Phase 01) into compact, typed per-ticker "views" that the Phase 04 debate agents will consume. Three workers: technical (pandas-ta), sentiment (aggregates Gemini briefs), and a thin fundamentals stub.

## Depends on
- Phase 01 (Upstox candles + `news_briefs` table populated).

## Deliverables

```
src/
└── signals/
    ├── __init__.py
    ├── base.py            # pydantic View base + TechnicalView/SentimentView/FundamentalsView
    ├── technical.py       # pandas-ta indicators on rolling Upstox candles
    ├── sentiment.py       # time-weighted aggregate over news_briefs
    └── fundamentals.py    # stub: market cap, sector, day range from Upstox instrument endpoint

tests/
├── fixtures/
│   ├── candles_reliance_1m.csv
│   └── briefs_hdfcbank.json
├── test_technical.py
├── test_sentiment.py
└── test_fundamentals.py
```

Add dep: `pandas-ta`.

## Schemas (`src/signals/base.py`)

```python
class View(BaseModel):
    symbol: str
    generated_at: datetime

class TechnicalView(View):
    rsi_14: float
    macd_state: Literal["bull_cross", "bear_cross", "neutral"]
    macd_cross_age_min: int | None
    vwap_status: Literal["above", "below", "at"]
    ema_stack: Literal["bullish", "bearish", "mixed"]   # 9>21>50 etc
    atr_14: float
    support: float
    resistance: float
    score: float  # -1..+1 summary

class SentimentView(View):
    window_minutes: int
    n_briefs: int
    weighted_direction: float  # -1..+1
    dominant_event_type: str | None
    max_magnitude: int
    most_recent_brief_id: str | None
    score: float  # -1..+1

class FundamentalsView(View):
    market_cap: float
    sector: str
    day_high: float
    day_low: float
    day_change_pct: float
```

## Implementation steps

1. **`technical.py`**
   - `score(symbol: str, candles: pd.DataFrame) -> TechnicalView`
   - Computes RSI(14), MACD (12/26/9), VWAP, EMA(9/21/50), ATR(14); derives `support`/`resistance` from last 20-bar swing high/low; produces a summary `score` combining MACD state, RSI extremes, and VWAP status (deterministic formula, document it in the docstring).
2. **`sentiment.py`**
   - `score(symbol: str, now: datetime, window_minutes: int = 60) -> SentimentView`
   - Reads `news_briefs` where `now - window_minutes <= generated_at <= now` and `symbol in tickers`.
   - Weighted by `magnitude * exp(-age_minutes / 30)` (half-life 30 min).
   - `weighted_direction` sums `+1` for bullish, `-1` for bearish, `0.3 * sign` for mixed, 0 for neutral.
3. **`fundamentals.py`** — thin wrapper over Upstox instrument endpoint; cache response for 1 hour per symbol.

## Acceptance criteria

- [ ] `pytest tests/test_technical.py` passes on `candles_reliance_1m.csv`:
  - RSI, MACD values match hand-computed reference (assert close within 1e-3).
  - MACD cross detection identifies at least one cross in the fixture at the expected bar.
- [ ] `pytest tests/test_sentiment.py` passes on `briefs_hdfcbank.json`:
  - Weighted direction computed correctly for a known mix of 3 bullish + 1 bearish briefs.
  - Empty window returns `SentimentView` with `n_briefs=0` and `score=0.0` (no divide-by-zero).
- [ ] `pytest tests/test_fundamentals.py` passes with mocked Upstox responses; cache hit on second call is asserted.
- [ ] `python -m src.signals.technical --symbol RELIANCE` (CLI smoke) prints a `TechnicalView` for the latest live candles.

## Reference
- [`PLAN.md`](../PLAN.md) § "Phase 2 — Signal Workers"
- pandas-ta docs: https://github.com/twopirllc/pandas-ta

## Out of scope
- Any agent or LLM reasoning over these views → Phase 04.
- Multi-timeframe composition (1m + 15m + 1d) — document as a future extension.
