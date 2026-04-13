# Phase 01 — Data + News Pipeline

## Goal
Build the ingest layer: market data from Upstox + financial news from RSS/Marketaux, with a two-stage FinBERT → Gemini 3.1 Pro processor that turns raw headlines into structured briefs the Sonnet agents will consume in Phase 04. After this phase, the rest of the system can ask "what's the latest price of X?" and "what structured news exists for X?" via typed calls.

## Depends on
- Phase 00 (config, LLM clients, SQLite store).

## Deliverables

```
src/
├── data/
│   ├── __init__.py
│   ├── upstox_client.py      # historical candles, WebSocket ticks, positions
│   ├── rss_poller.py         # Moneycontrol + Livemint feedparser loop
│   └── marketaux_client.py   # Marketaux free tier wrapper
└── news/
    ├── __init__.py
    ├── finbert_filter.py     # local CPU classifier, trims firehose
    ├── gemini_deep_pass.py   # structured news brief generator
    └── pipeline.py           # orchestrates: RSS → filter → deep pass → SQLite → Qdrant

tests/
├── fixtures/
│   ├── rss_moneycontrol.xml
│   ├── rss_livemint.xml
│   └── news_briefs_canned.json
├── test_upstox_client.py
├── test_rss_poller.py
└── test_news_pipeline.py
```

Add these deps: `upstox-python-sdk`, `feedparser`, `transformers`, `torch` (CPU only), `qdrant-client`.

## Schemas (pydantic, define in `src/news/pipeline.py`)

```python
class RawHeadline(BaseModel):
    id: str                   # sha256(url)
    source: Literal["moneycontrol", "livemint", "marketaux"]
    url: str
    title: str
    body: str | None
    fetched_at: datetime

class NewsBrief(BaseModel):
    headline_id: str
    tickers: list[str]         # watchlist symbols mentioned
    event_type: Literal["earnings", "guidance", "mna", "regulatory",
                        "macro", "management_change", "product", "legal", "other"]
    direction: Literal["bullish", "bearish", "mixed", "neutral"]
    magnitude: int             # 1-5
    time_sensitivity: Literal["immediate", "intraday", "multi_day", "slow"]
    rationale: str             # 1-2 sentences
    counter_considerations: str
    generated_at: datetime
```

## Implementation steps

1. **`upstox_client.py`**
   - `get_candles(symbol, interval, from_ts, to_ts) -> pd.DataFrame`
   - `async stream_ticks(symbols: list[str]) -> AsyncIterator[Tick]` via Upstox WebSocket
   - `get_positions() -> list[Position]`
   - All wrapped in retry; raise typed `UpstoxAuthError` on token expiry so Phase 08's 2FA refresher can catch it.
2. **`rss_poller.py`** — async loop polling Moneycontrol + Livemint RSS every 30s; dedupe by `id = sha256(url)`; write new rows to `news_raw` table.
3. **`marketaux_client.py`** — pull sentiment-tagged news for a given watchlist once every ~4 min; same write path.
4. **`finbert_filter.py`**
   - Load `ProsusAI/finbert` once on import (sticks in memory).
   - `classify(headline: RawHeadline) -> tuple[Literal["pos","neg","neu"], float]`
   - `is_material(headline, watchlist) -> bool` returns True iff `|score| > 0.6` AND at least one watchlist symbol appears in title/body.
5. **`gemini_deep_pass.py`**
   - `async def process(headline: RawHeadline) -> NewsBrief` — one Gemini 3.1 Pro call, system prompt instructs structured-JSON output matching the `NewsBrief` schema, parse with pydantic.
   - On 429 / quota exhaustion, fall back to Groq Llama 3.3 with the same prompt (degraded-but-available mode). Log the fallback.
6. **`pipeline.py`**
   - Async orchestrator: drains `news_raw` → filters via FinBERT → enqueues material headlines for deep pass → writes `NewsBrief`s to `news_briefs` table → embeds each via `text-embedding-004` and upserts to Qdrant collection `news`.
   - Exposes `async def run_forever()` and `async def process_one(headline)` (for tests).

## Acceptance criteria

- [x] `pytest tests/test_upstox_client.py` passes. Uses a recorded fixture (via `vcr.py` or hand-crafted JSON) for `get_candles`; no live network in CI.
- [x] `pytest tests/test_rss_poller.py` passes parsing both fixture RSS files and asserts deduplication (feeding the same XML twice produces zero new rows the second time).
- [x] `pytest tests/test_news_pipeline.py` passes end-to-end on fixtures:
  - 10 headlines in, FinBERT keeps ~3, Gemini returns 3 canned `NewsBrief`s, 3 rows appear in `news_briefs`, 3 vectors appear in Qdrant (use an in-memory Qdrant for tests).
  - Parse-failure path tested: malformed Gemini response → Groq fallback is invoked.
- [x] `python -m src.news.pipeline --once --symbol RELIANCE` runs against live public feeds and prints at least one parsed brief to stdout.
- [x] `RUN_LIVE_API_TESTS=1 uv run pytest -m network` passes for the configured live services: Upstox public/authenticated endpoints, Livemint RSS, Moneycontrol graceful handling, Marketaux, Finnhub, and Qdrant. Gemini/Groq live smokes skip until those keys are configured.

## Verification notes

- Verified on 2026-04-11 with fixture tests plus live smoke tests.
- Moneycontrol currently redirects public RSS requests to a consent page, so the poller is required to degrade gracefully instead of failing the pipeline.
- The live CLI path remains functional through Livemint and Marketaux when Moneycontrol is unavailable.

## Reference
- [`PLAN.md`](../PLAN.md) § "Phase 1 — Data + News Pipeline"
- Upstox Python SDK: https://upstox.com/developer/api-documentation/
- FinBERT card: https://huggingface.co/ProsusAI/finbert
- Gemini structured-output docs: https://ai.google.dev/gemini-api/docs/structured-output

## Out of scope
- Aggregating briefs into a per-ticker sentiment score → Phase 02.
- Anyone calling these from an agent → Phase 04.
- Historical backfill (only live-forward for now).
