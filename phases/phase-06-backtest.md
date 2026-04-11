# Phase 06 — Backtest Harness

## Goal
Two backtest surfaces: (1) fast vectorbt parameter sweeps to find technical configs that aren't broken, and (2) a NautilusTrader harness that replays the full LangGraph pipeline event-by-event against historical data so we have *live-parity* confidence before flipping `LIVE=true`.

## Depends on
- Phase 02 (technical signals) — minimum
- Phase 04 (full agent graph) — for nautilus harness

## Deliverables

```
src/backtest/
├── __init__.py
├── vectorbt_harness.py    # parameter sweeps over technical signals
├── nautilus_harness.py    # event-driven replay using the real LangGraph
├── data_loader.py         # load historical candles from Upstox + local cache
└── metrics.py             # shared P&L, Sharpe, max DD, win rate

notebooks/
├── vectorbt_research.ipynb
└── nautilus_parity_check.ipynb

tests/backtest/
├── test_vectorbt_harness.py
├── test_nautilus_harness.py
└── fixtures/
    └── reliance_6m_1m.csv
```

Add deps: `vectorbt`, `nautilus_trader`.

## Implementation steps

1. **`data_loader.py`** — `load_candles(symbol, start, end, interval) -> pd.DataFrame`. Checks local parquet cache first (`data/hist/`), falls back to Upstox historical API, writes cache.
2. **`vectorbt_harness.py`**
   - Expose `sweep(symbol, param_grid) -> pd.DataFrame`
   - Param grid over RSI thresholds, MACD fast/slow/signal, ATR-based SL multipliers
   - Return metrics per combo: expectancy, Sharpe, max DD, trade count, time-under-water
   - Filter: reject any combo with fewer than 30 trades or expectancy < 0
3. **`nautilus_harness.py`**
   - Register a custom `NautilusStrategy` that wraps `src.agents.graph.run_debate`
   - Historical candles stream through NautilusTrader's event loop as if live
   - For each simulated "event" (bar close, news brief playback) the strategy builds a `DebateInput` and invokes the graph with **stubbed LLM calls** using a replay cache (real LLM calls in a backtest would be cost-prohibitive)
   - Replay cache: first backtest run calls real Sonnet and caches `(state_hash → decision)`; subsequent runs use the cache for determinism
4. **`notebooks/nautilus_parity_check.ipynb`** — runs the last N paper-mode days through the nautilus harness and compares equity curves; divergence > 1% is a bug.

## Acceptance criteria

- [ ] `pytest tests/backtest/test_vectorbt_harness.py` — fixture sweep completes and returns a non-empty DataFrame with all expected columns. Reproducibility: same seed yields same metrics.
- [ ] `pytest tests/backtest/test_nautilus_harness.py` — playback over a 1-day fixture produces at least one trade; the decision cache persists and the second run calls zero LLMs.
- [ ] `python -m src.backtest.vectorbt_harness --symbol NIFTY50 --lookback 180` runs a sweep on real Upstox historical data and prints the top-10 param combos.
- [ ] `nautilus_parity_check.ipynb` run-all cell executes without error and produces two overlaid equity curves within 1% tolerance.

## Reference
- [`PLAN.md`](../PLAN.md) § "Phase 5 — Backtest & Tune"
- NautilusTrader: https://nautilustrader.io/docs/

## Out of scope
- ML-driven alpha (Qlib integration) — future phase.
- Options backtesting — start with cash equities only.
