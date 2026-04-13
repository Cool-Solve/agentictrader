# agentic-trader

Bootstrap through Phase 10 repo-side dashboard and live-readiness support for an agentic Indian-equities trading stack.

## Quick start

1. Copy `.env.example` to `.env`.
2. Choose `LLM_PROVIDER=anthropic` or `LLM_PROVIDER=fireworks`, then fill in the matching API key and model settings. `UPSTOX_SANDBOX_ACCESS_TOKEN` is optional and only needed for the sandbox order-placement smoke. `UPSTOX_ACCESS_TOKEN_FILE` defaults to `~/.upstox-token` for the Phase 08 refresh flow.
3. Run `uv sync`.
4. Run `uv run pytest` for the deterministic fixture suite.
5. Run `RUN_LIVE_API_TESTS=1 uv run pytest -m network` for real external API smoke tests.

## What is implemented

- Phase 00 bootstrap scaffold: env loading, LLM clients, SQLite journals.
- Phase 01 ingest layer: Upstox client, RSS poller, Marketaux wrapper, FinBERT filter, Gemini/Groq news brief pipeline, Qdrant upserts.
- Phase 02 signal workers: technical, sentiment, and fundamentals views with offline fixtures plus live CLI smokes.
- Phase 03 tool registry: NSE, macro, memory, chart vision, quick backtest, web, code interpreter, risk lenses, and social tools, plus a live `python -m src.tools.smoke` runner.
- Phase 04 multi-agent debate: LangGraph bull/bear/researcher/risk/portfolio flow, prompt-cached Anthropic-compatible nodes, debate journaling, Qdrant transcript memory, fixture graph tests, and a real live-provider + Upstox smoke.
  - `web_search` prefers the locally running Google AI Scraper shared backend when available.
  - `economic_calendar` is sourced from Zerodha's economic calendar page for deterministic India-market coverage.
- Phase 05 execution + paper mode: paper broker with slippage/costs, persistent paper positions, risk engine kill-switches, event-driven orchestrator, deterministic stop/target exits, Telegram notifications, drawdown drill CLI, and real execution smokes for live-data-plus-paper plus Upstox sandbox order placement.
- Phase 06 backtest harness: live Upstox historical loader, bounded parameter sweep CLI, bounded live replay CLI, and opt-in live-network tests for both paths.
- Phase 07 observability: SQLite-backed system events, heartbeats, portfolio and signal snapshots, shared dashboard query/read models, seeded dashboard fixtures, and Telegram `/status`, `/positions`, `/health`, `/last_debate`, `/pause`, `/resume`, `/kill` command handlers.
- Phase 08 live readiness (repo-owned portion): Upstox token-file auth reload, canary exposure cap enforcement, readiness reporting, budget/network-partition drills, a market-data supervisor fallback path, and a macOS launchd deployment runbook under [`deploy/`](./deploy/).
- Phase 10 dashboard v2: a FastAPI + React operator cockpit with SSE live updates, watchlist management, manual debate triggers, and operator controls. The legacy Streamlit dashboard has been removed.

## Notes

- Full FinBERT support is best on Python 3.12 or 3.13 because PyTorch support can lag behind newer interpreters.
- Moneycontrol's public RSS endpoint currently redirects to a consent page, so the live poller degrades gracefully and relies on Livemint plus Marketaux when Moneycontrol is unavailable.
- Fireworks can be used through the Anthropic SDK path by setting `LLM_PROVIDER=fireworks`, `FIREWORKS_BASE_URL=https://api.fireworks.ai/inference`, and `FIREWORKS_MODEL=accounts/fireworks/routers/kimi-k2p5-turbo`.
- Upstox access tokens expire daily at 03:30 IST and need a fresh OAuth login.
- The live wrappers now prefer `UPSTOX_ACCESS_TOKEN_FILE` over `UPSTOX_ACCESS_TOKEN` when the token file exists.
- Real live order placement remains gated behind both `LIVE=true` and `CANARY=true`.
- The sandbox order smoke uses `UPSTOX_SANDBOX_ACCESS_TOKEN` and validates payloads without risking real trades.

## Testing

- Deterministic tests: `uv run pytest`
- Live integration tests: `RUN_LIVE_API_TESTS=1 uv run pytest -m network`
- Dashboard tests: `uv run pytest tests/dashboard/test_queries.py tests/dashboard/test_read_models.py tests/dashboard/test_telegram_commands.py tests/dashboard/test_dashboard_v2_watchlist.py`
- Dashboard live smokes: `RUN_LIVE_API_TESTS=1 uv run pytest tests/dashboard/test_live_observability.py -m network`
- Dashboard frontend deps: `cd dashboard_v2/frontend && npm ci`
- Dashboard app (dev): `uv run python -m dashboard_v2` and `cd dashboard_v2/frontend && npm run dev`
- Dashboard app (prod): `cd dashboard_v2/frontend && npm run build && uv run python -m dashboard_v2`
- News pipeline CLI: `uv run python -m src.news.pipeline --once --symbol RELIANCE`
- Phase 06 vector sweep smoke: `RUN_LIVE_API_TESTS=1 uv run pytest tests/backtest/test_vectorbt_harness.py -m network`
- Phase 06 replay smoke: `RUN_LIVE_API_TESTS=1 uv run pytest tests/backtest/test_nautilus_harness.py -m network`
- Debate live smoke: `RUN_LIVE_API_TESTS=1 uv run pytest tests/agents/test_live_graph.py -m network`
- Execution live smokes: `RUN_LIVE_API_TESTS=1 uv run pytest tests/execution/test_live_execution.py -m network`
- Phase 08 auth/runtime tests: `uv run pytest tests/test_upstox_auth.py tests/execution/test_risk.py tests/execution/test_orchestrator.py tests/execution/test_readiness.py tests/deploy/test_phase8_scripts.py`
- Phase 08 live token/websocket smokes: `RUN_LIVE_API_TESTS=1 uv run pytest tests/test_live_integrations.py -m network -k 'upstox_positions_live_via_token_file or upstox_stream_ticks_live'`
- Vector sweep CLI: `uv run python -m src.backtest.vectorbt_harness --symbol RELIANCE --lookback 180 --force-refresh`
- Replay CLI: `uv run python -m src.backtest.nautilus_harness --symbol RELIANCE --lookback-sessions 1 --max-events 1 --force-refresh --live-llm`
- Debate CLI: `uv run python -m src.agents.graph --dry-run --symbol RELIANCE`
- Execution drills: `uv run python -m src.execution.drill --drawdown 0.02`, `uv run python -m src.execution.drill --mode budget`, `uv run python -m src.execution.drill --mode network_partition`
- Readiness report: `uv run python -m src.execution.readiness`
- Deploy runbook: [`deploy/README.md`](./deploy/README.md)
- Tool smoke: `uv run python -m src.tools.smoke`
- Signal CLIs: `uv run python -m src.signals.technical --symbol RELIANCE`, `uv run python -m src.signals.fundamentals --symbol RELIANCE`, `uv run python -m src.signals.sentiment --symbol TCS --window-minutes 240`
- Detailed test matrix and credential requirements: [`docs/TESTING.md`](./docs/TESTING.md)
