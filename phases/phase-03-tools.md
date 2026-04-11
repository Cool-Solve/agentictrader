# Phase 03 — Advanced Tools

## Goal
Build the full tool registry the Phase 04 Sonnet agents call into. Every tool has the same typed interface, the same budget accounting, and the same journaling discipline. This is the single biggest phase by LoC but each tool is independent — an agent can knock them off one at a time.

## Depends on
- Phase 00 (LLM clients, SQLite store)
- Phase 01 (Upstox candles for tools that need them)

## Deliverables

```
src/tools/
├── __init__.py
├── base.py                # ToolResult, ToolRegistry, BudgetExceeded
├── nse.py                 # options_chain, put_call_ratio, fii_dii_flows,
│                          # delivery_percentage, india_vix, corporate_actions,
│                          # sector_heatmap, bulk_block_deals
├── macro.py               # global_cues, economic_calendar, earnings_calendar
├── memory.py              # memory.recall, memory.upsert (Qdrant)
├── vision.py              # chart_vision (mplfinance + Gemini 3.1 Pro)
├── backtest_lite.py       # quick_backtest (vectorbt thin wrapper)
├── web.py                 # web_search via Google AI Scraper MCP (fallback: Tavily)
├── code.py                # code_interpreter (restricted-python sandbox)
├── risk_lenses.py         # correlation_check, position_heat
└── social.py              # reddit_sentiment, google_trends (optional — Tier D)

tests/tools/
├── test_base.py
├── test_nse.py
├── test_macro.py
├── test_memory.py
├── test_vision.py
├── test_backtest_lite.py
├── test_web.py
├── test_code.py
├── test_risk_lenses.py
└── fixtures/              # recorded NSE JSON, sample candles, canned Gemini responses
```

Add deps: `nselib`, `jugaad-data`, `yfinance`, `finnhub-python`, `vectorbt`, `mplfinance`, `RestrictedPython`, `praw`, `pytrends`.

## The contract (`src/tools/base.py`)

```python
class ToolResult(BaseModel):
    name: str
    value: Any
    evidence: list[str]      # human-readable sources / citations
    timestamp: datetime
    cost_units: int = 1      # counts against per-debate budget
    fresh_for_seconds: int   # consumer can skip re-fetch within this window

class ToolError(ToolResult):
    error: str

class ToolRegistry:
    def register(self, name: str, fn: Callable, tags: set[str]): ...
    def list_tools(self, tag: str | None = None) -> list[str]: ...
    async def call(self, name: str, **kwargs) -> ToolResult: ...
    # Enforces the per-debate budget (default 8 cost_units).
    # Logs every call to the `tool_calls` SQLite table.

class BudgetExceeded(Exception): ...
```

Every tool module registers its callables into a single module-level `registry` imported by Phase 04.

## Per-tool spec

### Tier A — NSE microstructure (`nse.py`)
Primary: `nselib`. Fallback: `jugaad-data` via `@with_nse_fallback` decorator that catches any exception from the primary and retries through the fallback. Each tool caches on disk (`data/cache/nse/`) with per-tool TTLs:
- `options_chain`: 180s
- `put_call_ratio`: 180s (derived from options_chain, no extra fetch)
- `fii_dii_flows`: 86400s (daily data)
- `delivery_percentage`: 86400s
- `india_vix`: 60s
- `corporate_actions`: 3600s
- `sector_heatmap`: 60s
- `bulk_block_deals`: 86400s

### Tier B — Macro (`macro.py`)
- `global_cues()` — yfinance multi-ticker fetch for `^NSEI`, `YM=F`, `NQ=F`, `CL=F`, `BZ=F`, `USDINR=X`, `^TNX`. Cache 60s.
- `economic_calendar(days_ahead=7)` — Finnhub `/calendar/economic?from=...&to=...&country=IN`. Cache 3600s.
- `earnings_calendar(watchlist)` — nselib `nse_events()`, filter to watchlist. Cache 3600s.

### Tier C — Intelligence
- `memory.recall(query, filters, k=5)` — embed query via `text-embedding-004`, search Qdrant with payload filters, return top-k briefs/transcripts with their metadata.
- `memory.upsert(kind, text, payload)` — auto-embed and store. Used by Phase 05 to save post-trade journal entries.
- `chart_vision(symbol, timeframe)` — render last 200 bars via `mplfinance` to PNG; base64-encode; send to Gemini 3.1 Pro with a "describe patterns, support, resistance, recent character change" prompt; parse structured output. Cache result for 90s keyed on `(symbol, timeframe, candles_hash)`.
- `quick_backtest(params, symbol, lookback_days=90)` — vectorbt runs a minimal signal through historical candles; returns `{expectancy, win_rate, max_dd, n_trades}`.
- `web_search(query)` — invoke Google AI Scraper MCP if available, else Tavily (if key present), else raise. Summarize via Groq Llama before returning.
- `code_interpreter(code)` — RestrictedPython eval with `{pd, np, ta, candles}` injected; 5-second wall clock; captures stdout. No filesystem, no network.

### Tier C — Risk lenses
- `correlation_check(new_symbol, current_positions)` — Pearson correlation over last 30 days of daily returns; flag anything > 0.7.
- `position_heat()` — total $ at risk based on stop-losses; % of portfolio.

### Tier D — Social (optional)
- `reddit_sentiment(symbol)` — PRAW top posts from r/IndianStockMarket + r/StockMarketIndia in last 24h, run through FinBERT, aggregate.
- `google_trends(symbol)` — pytrends 30d trajectory.

## Acceptance criteria

- [ ] `pytest tests/tools/` passes fully offline using fixtures (recorded NSE JSON, canned Gemini responses, etc.).
- [ ] `test_base.py` covers:
  - Budget enforcement: calling tools with total `cost_units > 8` raises `BudgetExceeded`.
  - Every call appears as a row in `tool_calls` with inputs, outputs, and duration.
  - Cache hit short-circuits the underlying function (assert via a mock counter).
- [ ] `test_nse.py` covers:
  - Primary `nselib` path returns expected fields on fixture.
  - Fallback path is triggered when primary raises (monkeypatch primary to throw).
- [ ] `test_vision.py` covers: chart rendered → Gemini called once → second call within 90s hits cache (zero extra Gemini calls).
- [ ] `test_code.py` asserts that `import os` / filesystem access / network access are blocked inside `code_interpreter`.
- [ ] `python -m src.tools.smoke` calls every registered tool once against live data (except social Tier D) and prints a summary table. Any tool that errors gets flagged red.

## Reference
- [`PLAN.md`](../PLAN.md) § "Advanced Tools the Agent Can Call", § "Phase 2.5 — Advanced Tools"
- nselib PyPI: https://pypi.org/project/nselib/
- jugaad-data: https://github.com/jugaad-py/jugaad-data
- RestrictedPython: https://github.com/zopefoundation/RestrictedPython

## Out of scope
- Which tool which agent should call → Phase 04.
- LLM prompts that instruct agents about tool use → Phase 04.
