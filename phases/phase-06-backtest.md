# Phase 06 — Backtest Harness

## Goal
Ship two live-network backtest surfaces that stay close to the production code path:

1. A bounded parameter sweep over real Upstox historical candles to sanity-check technical configurations.
2. A bounded replay harness in [`src/backtest/nautilus_harness.py`](../src/backtest/nautilus_harness.py) that reuses the real LangGraph debate flow and paper broker, with live external calls enabled when requested.

This phase is intentionally live-first. Phase 06 tests are not fixture-driven.

## Depends on
- Phase 02 (signal workers)
- Phase 04 (multi-agent debate)
- Phase 05 (execution + paper mode)

## Deliverables

```text
src/backtest/
├── __init__.py
├── data_loader.py         # real Upstox historical loader + local cache + force_refresh
├── metrics.py             # shared expectancy / Sharpe / max DD / time-under-water helpers
├── vectorbt_harness.py    # bounded parameter sweeps on live historical candles
└── nautilus_harness.py    # bounded live-parity replay using the real graph + paper broker

notebooks/
├── vectorbt_research.ipynb
└── nautilus_parity_check.ipynb

tests/backtest/
├── test_vectorbt_harness.py
└── test_nautilus_harness.py
```

Add deps: `vectorbt`, `nautilus_trader`.

## Implementation Progress

- [x] `src/backtest/data_loader.py` loads real Upstox historical candles, writes a local cache, and supports `force_refresh`.
- [x] `src/backtest/metrics.py` exposes reusable summary helpers for sweep and replay output.
- [x] `src/backtest/vectorbt_harness.py` runs bounded live historical sweeps and prints ranked results from a CLI.
- [x] `src/backtest/nautilus_harness.py` runs a bounded replay against the real graph/paper-broker path and emits a structured JSON summary.
- [x] `tests/backtest/test_vectorbt_harness.py` validates the live Upstox sweep path under `@pytest.mark.network`.
- [x] `tests/backtest/test_nautilus_harness.py` validates the bounded live replay path under `@pytest.mark.network`.
- [x] `notebooks/vectorbt_research.ipynb` exists as a light exploration entrypoint for the sweep harness.
- [x] `notebooks/nautilus_parity_check.ipynb` exists as a light exploration entrypoint for replay runs.

## Implementation Notes

1. **`data_loader.py`**
   - `load_candles(symbol, start, end, interval, force_refresh=False)` pulls from Upstox historical APIs and writes a local CSV cache under the selected data directory.
   - `force_refresh=True` bypasses the candle cache so the Phase 06 live tests always make a real market-data call.
2. **`vectorbt_harness.py`**
   - `sweep(symbol, param_grid, lookback_days=180, interval="1d") -> pd.DataFrame`
   - Live sweep inputs: RSI thresholds, MACD fast/slow/signal values, ATR stop and target multipliers.
   - Output includes parameter columns plus `expectancy`, `sharpe`, `max_drawdown`, `trade_count`, `win_rate`, `total_return`, `time_under_water`, candle count, and source metadata.
3. **`nautilus_harness.py`**
   - `run_replay(symbol, lookback_sessions=1, interval="15m", max_events=2, live_llm=False, tool_profile="smoke") -> ReplaySummary`
   - Replay storage defaults to `data/backtest/` so bounded historical runs do not pollute the main paper-trading journal.
   - `--live-llm` enables the real LangGraph path. `tool_profile="smoke"` keeps the run bounded while still allowing real tool/API use.
   - `force_refresh=True` clears relevant cache paths before the replay builds its live context.
4. **Notebooks**
   - Notebook cells are convenience entrypoints only. They are not part of the gating acceptance criteria for this phase.

## Acceptance Criteria

- [x] `RUN_LIVE_API_TESTS=1 uv run pytest tests/backtest/test_vectorbt_harness.py -m network`
- [x] `RUN_LIVE_API_TESTS=1 uv run pytest tests/backtest/test_nautilus_harness.py -m network`
- [x] `uv run python -m src.backtest.vectorbt_harness --symbol RELIANCE --lookback 180 --force-refresh`
- [x] `uv run python -m src.backtest.nautilus_harness --symbol RELIANCE --lookback-sessions 1 --max-events 1 --force-refresh --live-llm`

## Verification Notes

- Verified on 2026-04-13 with both Phase 06 live pytest commands plus both live CLI certification commands.
- The replay smoke is intentionally bounded and currently takes a few minutes because it exercises the real five-node Sonnet debate graph.
- The notebook files are convenience entrypoints and remain non-gating by design.

## Reference
- [`PLAN.md`](../PLAN.md) § "Implementation Phases"
- [`docs/TESTING.md`](../docs/TESTING.md)
- NautilusTrader docs: https://nautilustrader.io/docs/

## Out of Scope
- Historical news reconstruction or time-correct news replay.
- Large batch backtests that would burn through the daily debate budget in normal usage.
- ML-driven alpha research and options backtesting.
