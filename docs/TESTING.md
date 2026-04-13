# Testing

This repo now has two testing layers:

1. Deterministic fixture tests for Phases 00 through 08.
2. Opt-in live API smoke tests for the real external services.

Phase 06 intentionally lives in the second layer. The backtest tests are live-network checks only. Phase 07 adds both deterministic dashboard data/read-model coverage and opt-in live observability smokes. Phase 08 adds deterministic auth/deploy/runtime drills plus opt-in live token-file and websocket smokes. Phase 10 makes `dashboard_v2` the only supported operator UI.

## Deterministic suite

Run:

```bash
uv run pytest
```

This covers:

- bootstrap imports and SQLite initialization
- Upstox candle parsing and typed auth errors via fixtures
- RSS parsing and deduplication via fixtures
- news pipeline end-to-end behavior via fixtures
- signal workers via recorded candles/news briefs
- tool registry, caching, journaling, NSE fallback behavior, chart vision caching, code sandbox restrictions, risk lenses, and social tools via fixtures
- multi-agent debate graph flow, prompt caching, and schema-repair behavior via fixtures
- execution broker math, risk vetoes, event-driven orchestration, and the drawdown/budget/network-partition drills
- Phase 08 token-file auth helpers, readiness reporting, and deploy script entrypoints
- dashboard query aggregation, read models, seeded operator cockpit data, and Telegram command handlers

These tests are designed to run without live network calls.

## Live API suite

Run:

```bash
RUN_LIVE_API_TESTS=1 uv run pytest -m network
```

Network tests are skipped by default so the normal suite stays stable. Set `SKIP_NETWORK=1` to force-skip them even when `RUN_LIVE_API_TESTS=1`.

## Live coverage matrix

`tests/test_bootstrap.py`
- `test_primary_llm_network_smoke`
- Requires: active LLM provider key (`ANTHROPIC_API_KEY` when `LLM_PROVIDER=anthropic`, `FIREWORKS_API_KEY` when `LLM_PROVIDER=fireworks`)
- Verifies: the configured primary Anthropic-compatible client can answer a trivial prompt

`tests/agents/test_live_graph.py`
- `test_live_graph_end_to_end`
- Requires: active LLM provider key plus `UPSTOX_ACCESS_TOKEN`
- Verifies: the Phase 04 debate graph can build live state from Upstox, run all five configured Anthropic-compatible nodes, persist a debate row, and increment the daily debate counter
- Note: the live smoke narrows the tool subset to keep the run repeatable and reasonably fast while still exercising the real end-to-end graph

`tests/execution/test_live_execution.py`
- `test_upstox_sandbox_order_smoke`
- Requires: `UPSTOX_SANDBOX_ACCESS_TOKEN`
- Verifies: the Phase 05 execution adapter can place a real order request against the official Upstox sandbox and map the response into a typed `Fill`

`tests/execution/test_live_execution.py`
- `test_live_debate_to_paper_execution_smoke`
- Requires: active LLM provider key plus `UPSTOX_ACCESS_TOKEN`
- Verifies: the orchestrator can build live market state, run a real debate, apply Phase 05 risk gating, and either journal a paper fill or cleanly return a no-trade outcome

`tests/dashboard/test_live_observability.py`
- `test_live_runtime_observability_smoke`
- Requires: `UPSTOX_ACCESS_TOKEN`
- Verifies: the observability runtime path can journal live-ish execution state, refresh signal/portfolio snapshots, and satisfy overview/watchlist/portfolio/health dashboard queries

`tests/dashboard/test_live_observability.py`
- `test_live_news_observability_smoke`
- Requires: `MARKETAUX_API_KEY` plus `GOOGLE_API_KEY` or `GROQ_API_KEY`
- Verifies: a real Marketaux headline can be stored as raw news, processed into analysis runs plus a brief, and reconstructed via the dashboard lineage queries

`tests/backtest/test_vectorbt_harness.py`
- `test_vectorbt_harness_live_sweep`
- Requires: public Upstox historical access
- Verifies: the Phase 06 sweep path fetches fresh live historical candles and returns a non-empty ranked metrics frame

`tests/backtest/test_nautilus_harness.py`
- `test_nautilus_harness_live_replay`
- Requires: active LLM provider key plus `UPSTOX_ACCESS_TOKEN`
- Verifies: the bounded Phase 06 replay path can fetch live historical candles, build live replay context, run at least one real LangGraph debate, and persist replay debate rows

`tests/test_live_integrations.py`
- `test_upstox_public_historical_candles_live`
- Requires: none beyond public Upstox access
- Verifies: live V3 candle endpoint returns real data

`tests/test_live_integrations.py`
- `test_upstox_authenticated_profile_live`
- Requires: `UPSTOX_ACCESS_TOKEN`
- Verifies: authenticated REST profile endpoint works

`tests/test_live_integrations.py`
- `test_upstox_positions_live_via_wrapper`
- Requires: `UPSTOX_ACCESS_TOKEN`
- Verifies: the repo's typed `UpstoxClient.get_positions()` works on live credentials

`tests/test_live_integrations.py`
- `test_upstox_positions_live_via_token_file`
- Requires: `UPSTOX_ACCESS_TOKEN`
- Verifies: the live wrapper prefers the Phase 08 token file path when it is populated

`tests/test_live_integrations.py`
- `test_upstox_stream_ticks_live`
- Requires: `UPSTOX_ACCESS_TOKEN`
- Verifies: websocket streaming can deliver a real tick when the market-data feed is active
- Note: this smoke skips if no live tick arrives within 30 seconds

`tests/test_live_integrations.py`
- `test_marketaux_watchlist_live`
- Requires: `MARKETAUX_API_KEY`
- Verifies: Marketaux returns real news rows for the configured symbols

`tests/test_live_integrations.py`
- `test_finnhub_quote_live`
- Requires: `FINNHUB_API_KEY`
- Verifies: Finnhub quote endpoint responds successfully

`tests/test_live_integrations.py`
- `test_qdrant_live_roundtrip`
- Requires: `QDRANT_URL`, `QDRANT_API_KEY`
- Verifies: real create/upsert/count/delete roundtrip against the Qdrant cluster

`tests/test_live_integrations.py`
- `test_livemint_rss_live_returns_entries`
- Requires: none
- Verifies: the live Livemint RSS feed still parses into headlines

`tests/test_live_integrations.py`
- `test_moneycontrol_rss_live_degrades_gracefully`
- Requires: none
- Verifies: the live Moneycontrol RSS path does not crash even when it returns a consent page instead of feed XML

`tests/test_live_integrations.py`
- `test_gemini_live_embed_smoke`
- Requires: `GOOGLE_API_KEY`
- Verifies: Gemini embedding API is usable for the news vector path

`tests/test_live_integrations.py`
- `test_gemini_live_generate_smoke`
- Requires: `GOOGLE_API_KEY`
- Verifies: the configured Gemini generation model can answer a trivial prompt

`tests/test_live_integrations.py`
- `test_groq_live_completion_smoke`
- Requires: `GROQ_API_KEY`
- Verifies: Groq fallback path can return a trivial completion

`tests/tools/test_live_tools.py`
- `test_technical_signal_live_smoke`
- Requires: public Upstox candle access plus the Upstox instrument master file
- Verifies: live candles resolve to a real `TechnicalView`

`tests/tools/test_live_tools.py`
- `test_fundamentals_live_smoke`
- Requires: `UPSTOX_ACCESS_TOKEN`
- Verifies: live quote/fundamentals enrichment returns a valid `FundamentalsView`

`tests/tools/test_live_tools.py`
- `test_sentiment_live_smoke`
- Requires: at least one fresh local `news_briefs` row
- Verifies: sentiment aggregation can score a ticker from real stored briefs

`tests/tools/test_live_tools.py`
- `test_chart_vision_live_smoke`
- Requires: `GOOGLE_API_KEY`
- Verifies: Gemini multimodal chart analysis returns structured output

`tests/tools/test_live_tools.py`
- `test_web_and_social_live_smokes`
- Requires: none beyond network access
- Verifies: `web_search`, `google_trends`, and `reddit_sentiment` return non-error live results, including cached/rate-limit-aware Reddit public access and degraded provider paths when primary credentials/bridges are absent

`tests/tools/test_live_tools.py`
- `test_tool_smoke_runner_live`
- Requires: the locally configured live providers
- Verifies: `python -m src.tools.smoke` completes without any `FAIL` lines

## Current credential notes

- Upstox access tokens expire daily and must be refreshed.
- When the Upstox token expires, the authenticated Upstox live tests are expected to fail until a fresh OAuth login updates `~/.upstox-token` or `UPSTOX_ACCESS_TOKEN`.
- `UPSTOX_SANDBOX_ACCESS_TOKEN` is separate from the live OAuth token and is only needed for the sandbox order-placement smoke.
- Upstox sandbox validates order payloads and returns mock order IDs, but it does not simulate portfolio state or virtual funds.
- Moneycontrol may not expose a parseable public RSS response on every run because of consent gating.
- The Gemini and Groq live tests are expected to skip until those keys are configured locally.
- `chart_vision` uses Gemini when available and falls back to a heuristic parser only when the multimodal response is malformed.
- `economic_calendar` now uses Zerodha's economic calendar table for India-market events; Finnhub remains a secondary path only when it is actually accessible.
- `reddit_sentiment` falls back to Reddit's public JSON feed when Reddit API credentials are absent, caches responses locally for 5 minutes, and reuses cached data when rate-limit pressure is detected.

## Recommended commands

Run the deterministic suite first:

```bash
uv run pytest
```

Then run the live smoke layer:

```bash
RUN_LIVE_API_TESTS=1 uv run pytest -m network
```

For the specific debate live smoke, run:

```bash
RUN_LIVE_API_TESTS=1 uv run pytest tests/agents/test_live_graph.py -m network
```

For the Phase 05 execution live smokes, run:

```bash
RUN_LIVE_API_TESTS=1 uv run pytest tests/execution/test_live_execution.py -m network
```

For the Phase 08 deterministic auth/drill/deploy checks, run:

```bash
uv run pytest tests/test_upstox_auth.py tests/execution/test_risk.py tests/execution/test_orchestrator.py tests/execution/test_readiness.py tests/deploy/test_phase8_scripts.py
```

For the Phase 08 live token-file and websocket smokes, run:

```bash
RUN_LIVE_API_TESTS=1 uv run pytest tests/test_live_integrations.py -m network -k 'upstox_positions_live_via_token_file or upstox_stream_ticks_live'
```

For the dashboard deterministic checks, run:

```bash
uv run pytest tests/dashboard/test_queries.py tests/dashboard/test_read_models.py tests/dashboard/test_telegram_commands.py tests/dashboard/test_dashboard_v2_watchlist.py
```

For the Phase 07 live observability smokes, run:

```bash
RUN_LIVE_API_TESTS=1 uv run pytest tests/dashboard/test_live_observability.py -m network
```

For the dashboard frontend dependencies, run once:

```bash
cd dashboard_v2/frontend && npm ci
```

For the local operator cockpit in development, run:

```bash
uv run python -m dashboard_v2
cd dashboard_v2/frontend && npm run dev
```

For the single-server production build, run:

```bash
cd dashboard_v2/frontend && npm run build
uv run python -m dashboard_v2
```

For the Phase 06 backtest live checks, run:

```bash
RUN_LIVE_API_TESTS=1 uv run pytest tests/backtest/test_vectorbt_harness.py -m network
RUN_LIVE_API_TESTS=1 uv run pytest tests/backtest/test_nautilus_harness.py -m network
```

For the Phase 06 CLI certification path, run:

```bash
uv run python -m src.backtest.vectorbt_harness --symbol RELIANCE --lookback 180 --force-refresh
uv run python -m src.backtest.nautilus_harness --symbol RELIANCE --lookback-sessions 1 --max-events 1 --force-refresh --live-llm
```

For the direct CLI path, run:

```bash
uv run python -m src.agents.graph --dry-run --symbol RELIANCE
```

For the drawdown drill, run:

```bash
uv run python -m src.execution.drill --drawdown 0.02
```

For the Phase 08 readiness helpers, run:

```bash
uv run python -m src.execution.readiness
uv run python deploy/scripts/daily_2fa_refresh.py
deploy/scripts/canary.sh
```

For a broader real-world tools sweep, run:

```bash
uv run python -m src.tools.smoke
```
