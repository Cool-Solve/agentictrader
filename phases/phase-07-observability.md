# Phase 07 — Observability

> Historical note: the Streamlit cockpit described in this phase was removed on April 13, 2026 after Dashboard v2 became the only supported UI. The shared `src/dashboard/queries.py`, `src/dashboard/state.py`, `src/dashboard/snapshot_refresh.py`, and `src/dashboard/seed.py` modules remain in use.

## Goal
Build a proper local operator cockpit with a god-view across the whole trading system. The dashboard must make it possible to answer, without reading code or raw SQLite by hand:

- What is the bot doing right now?
- What does the full watchlist look like right now?
- What raw inputs and derived artifacts led to the current state?
- What did FinBERT decide, what did Gemini generate, and what brief was finally stored?
- What exact technical, sentiment, and fundamentals payloads fed a debate?
- Why did a symbol trigger, get vetoed, or get traded?
- What is the current portfolio and risk state?
- Are the news pipeline, debate graph, tools, and notifications healthy?

Keep SQLite as the single source of truth. The dashboard is local-only, fast to open, and drill-down friendly: every high-level tile should link to the underlying evidence rows.

## Depends on
- Phase 05 (execution writes fills + journal to SQLite)

Phase 09 integration is optional: if `propagated_impacts` exists later, the dashboard should light up that lineage automatically, but this phase must not depend on it.

## Deliverables

```
src/dashboard/
├── __init__.py
├── app.py                      # Streamlit entry; local-only operator cockpit
├── queries.py                  # all SQLite reads + aggregations live here
├── state.py                    # typed filter state + dashboard read models
├── snapshot_refresh.py         # refreshes watchlist/portfolio snapshots into SQLite
├── pages/
│   ├── overview.py             # top-line KPIs + session status
│   ├── watchlist.py            # "god view" over all tracked symbols
│   ├── signals.py              # full technical/sentiment/fundamentals payload explorer
│   ├── portfolio.py            # positions, exposure, P&L, drawdown, stops/targets
│   ├── lineage.py              # raw input -> summary -> signal -> debate -> trade trace
│   ├── timeline.py             # trigger -> debate -> veto/fill -> exit event stream
│   ├── debates.py              # transcript + decision + tool-call drilldown
│   ├── news.py                 # raw headlines, FinBERT pass, Gemini output, briefs, propagated impacts
│   ├── tools.py                # latency/error/cache-hit/provider telemetry
│   └── health.py               # heartbeats, stale components, alerts, freshness
├── components/
│   ├── kpi_cards.py
│   ├── charts.py
│   ├── tables.py
│   ├── timeline.py
│   └── json_view.py
└── seed.py                     # fixture/seed loader for local dashboard dev

src/notifications/
└── telegram_commands.py        # /status, /positions, /health, /pause, /resume, /kill

tests/dashboard/
├── test_queries.py
├── test_read_models.py
├── test_telegram_commands.py
├── test_live_observability.py
└── fixtures/
    └── README.md                 # generated test data via `src/dashboard/seed.py`

Supporting updates:
- `pyproject.toml`
- `src/config.py`
- `src/journal/sqlite_store.py`
- `src/agents/graph.py`
- `src/execution/orchestrator.py`
- `src/news/finbert_filter.py`
- `src/news/gemini_deep_pass.py`
- `src/news/pipeline.py`
- `src/tools/base.py`
- `README.md`
- `docs/TESTING.md`
```

Add deps: `streamlit`, `plotly`.

## Design rules

1. **Single source of truth.**
   - The dashboard does not scrape logs or hold hidden in-memory state.
   - If a card or chart exists, the underlying data must be queryable from SQLite.

2. **Operator-first drilldown.**
   - Every summary tile links to a concrete table, debate id, trade id, or event row.
   - No opaque "red/green" widget without evidence.

3. **Read-mostly local surface.**
   - The dashboard itself is read-only.
   - Remote control stays in Telegram; local control visibility is allowed, but mutating actions still go through the same orchestrator/Telegram command path.

4. **Graceful optional data.**
   - If later phases add more telemetry tables, the dashboard should show them.
   - If a table such as `propagated_impacts` does not exist yet, the dashboard hides that slice cleanly instead of crashing.

5. **Raw -> derived -> decision lineage is mandatory.**
   - A user must be able to start from a trade, a debate, a signal snapshot, or a news brief and walk the chain backward and forward.
   - Example chain: `news_raw` -> FinBERT filter result -> Gemini deep-pass output -> `news_brief` -> `signal_snapshot` -> debate input -> transcript/tool calls -> decision -> risk veto or fill.

## Journal additions required for the cockpit

The current `trades`, `positions`, `debates`, `tool_calls`, `news_raw`, and `news_briefs` tables are not enough for a real operator view. Extend `sqlite_store.py` with the following read/write helpers and backing tables:

```python
class SystemEvent(BaseModel):
    id: str
    source: Literal[
        "orchestrator", "news_pipeline", "signal_refresh",
        "debate_graph", "risk", "broker", "telegram", "dashboard"
    ]
    event_type: Literal[
        "heartbeat", "trigger", "debate_started", "debate_completed",
        "risk_veto", "order_submitted", "fill", "exit", "kill_switch",
        "alert", "command", "fallback", "error"
    ]
    level: Literal["info", "warning", "error"]
    symbol: str | None
    debate_id: str | None
    trade_id: str | None
    created_at: datetime
    payload: dict[str, Any]

class ServiceHeartbeat(BaseModel):
    service: str
    status: Literal["ok", "degraded", "stopped"]
    last_seen_at: datetime
    payload: dict[str, Any]

class PortfolioSnapshot(BaseModel):
    timestamp: datetime
    cash: float
    equity: float
    realized_pnl: float
    unrealized_pnl: float
    day_pnl: float
    open_positions: int
    gross_exposure: float
    net_exposure: float
    payload: dict[str, Any]

class NewsAnalysisRun(BaseModel):
    id: str
    headline_id: str
    stage: Literal["finbert_filter", "gemini_deep_pass"]
    model: str
    status: Literal["accepted", "rejected", "error"]
    created_at: datetime
    latency_ms: float | None
    input_payload: dict[str, Any]
    output_payload: dict[str, Any]

class SignalSnapshot(BaseModel):
    symbol: str
    generated_at: datetime
    technical: dict[str, Any] | None
    sentiment: dict[str, Any] | None
    fundamentals: dict[str, Any] | None
    event_type: str | None
    last_price: float | None
    position_qty: int
    last_brief_id: str | None
    last_debate_id: str | None
    trigger_state: str | None
    payload: dict[str, Any]
```

These tables power the cockpit pages:
- `system_events` gives the unified audit timeline.
- `service_heartbeats` powers freshness and stale-component warnings.
- `portfolio_snapshots` makes intraday equity, drawdown, and exposure charts possible.
- `news_analysis_runs` preserves the actual FinBERT and Gemini stages instead of only the final brief.
- `signal_snapshots` stores the full technical/sentiment/fundamentals payloads so the dashboard can show more than a single score.

## Pages / sections

1. **Overview**
   - Market session state, last heartbeat per service, start-of-day equity, current equity, day P&L, open positions, debates used today / 30, veto count, tool errors today, last headline ingest time.

2. **Watchlist**
   - One row per symbol in the active watchlist.
   - Show price/change, technical score, sentiment score, last material brief, last debate outcome, current position, freshness badges, trigger source, and whether the symbol is currently blocked by risk or cooldown.
   - This is the main "god view" page.

3. **Signals**
   - Full symbol drilldown for technical, sentiment, and fundamentals payloads, not just summary scores.
   - Show the latest snapshot plus the previous snapshot so it is obvious what changed before a trigger or debate.
   - Link every signal snapshot to the `NewsBrief` rows and debate ids that consumed it.

4. **Portfolio**
   - Open positions table with mark-to-market, unrealized P&L, realized P&L today, age, stop-loss distance, target distance, exposure share, and sector concentration.
   - Charts for intraday equity, drawdown, and exposure over time from `portfolio_snapshots`.

5. **Lineage**
   - One place to trace the entire chain from raw input to outcome.
   - Support starting from any of: `headline_id`, `brief_id`, `symbol`, `debate_id`, or `trade_id`.
   - Render linked stages: raw headline -> FinBERT output -> Gemini deep-pass output -> final brief -> signal snapshot -> debate input -> debate transcript/tool calls -> final decision -> fill/veto/exit.

6. **Timeline**
   - Unified chronological event stream from `system_events`.
   - A single trade should be traceable end-to-end: trigger received -> debate started -> debate completed -> risk veto or fill -> exit/flatten.
   - Filters: date, symbol, event type, severity, debate id.

7. **Debates**
   - Pick a `debate_id` and render:
     - debate input context,
     - bull case,
     - bear case,
     - researcher notes,
     - risk verdict,
     - PM decision,
     - full transcript,
     - ordered tool calls with inputs, outputs, provider, latency, cache-hit, and errors.

8. **News**
   - Raw headlines and processed `NewsBrief` rows with search/filter by symbol, event type, direction, and time sensitivity.
   - For each headline, show:
     - fetched source payload,
     - FinBERT label/confidence and pass/reject decision,
     - Gemini-generated summary / structured extraction,
     - final stored brief payload,
     - downstream linked symbols, debates, and trades.
   - If `propagated_impacts` exists later, show source brief -> propagated symbol lineage inline.

9. **Tools**
   - Heatmap and trend charts for tool-call count, latency, error rate, cache-hit rate, and provider/fallback usage.
   - Make it obvious when one provider is degrading or a tool is burning the debate budget.

10. **Health**
   - Heartbeat freshness by component: news poller, deep-pass worker, orchestrator, Telegram bot, dashboard refresh loop.
   - Latest alerts, kill-switch activations, fallback events, and recent errors.

## Telegram commands

- `/status` — equity, day P&L, positions count, debate budget used, last heartbeat freshness
- `/positions` — markdown table of open positions
- `/health` — per-service heartbeat status + newest alert/error
- `/last_debate` — formatted last debate decision + top reasoning points
- `/pause` — set `orchestrator.paused = true`
- `/resume` — clear pause
- `/kill` — flatten all positions and halt

Authorization: reject any message whose `chat_id` != `settings.TELEGRAM_OWNER_CHAT_ID`.

## Implementation steps

1. **Extend the journal first.**
   - Add `system_events`, `service_heartbeats`, `portfolio_snapshots`, `news_analysis_runs`, and `signal_snapshots`.
   - Add helpers such as `insert_system_event()`, `upsert_service_heartbeat()`, `insert_portfolio_snapshot()`, `insert_news_analysis_run()`, and `upsert_signal_snapshot()`.

2. **Instrument the runtime.**
   - `orchestrator.py` writes events for triggers, debate starts/completions, vetoes, fills, exits, pauses, resumes, and kill-switches.
   - `finbert_filter.py` persists the exact filter decision that kept or dropped a headline.
   - `gemini_deep_pass.py` persists the Gemini-generated summary / structured output metadata before it becomes a stored `NewsBrief`.
   - `news.pipeline.py` writes heartbeat/freshness events for ingest and deep-pass progress.
   - `agents.graph.py` persists enough debate-input context that the dashboard can show exactly what the PM saw when deciding.
   - `tools.base.py` keeps writing tool-call payloads and also emits degraded/fallback/error events into `system_events` when relevant.

3. **Build the query layer.**
   - Every dashboard read goes through `queries.py`.
   - No ORM; plain SQL + pandas + typed read-model helpers in `state.py`.
   - Queries must tolerate optional tables and empty DBs.

4. **Build the Streamlit cockpit.**
   - Sidebar filters: trading day, symbol, severity, trigger source, auto-refresh cadence.
   - Deep links between pages via `symbol`, `debate_id`, and `trade_id`.
   - Optimize for local use on a desktop first; tablet/mobile friendliness is a bonus, not the target.

5. **Refresh snapshots.**
   - `snapshot_refresh.py` maintains `signal_snapshots` and `portfolio_snapshots` on a fixed cadence and on important state transitions such as fills/exits.
   - A signal snapshot must contain the full signal payloads, not only headline scores.

6. **Telegram control stays lean.**
   - Commands should read from the same query layer the dashboard uses.
   - No duplicated SQL inside the bot handlers.

7. **Test with fixture SQLite.**
   - Seed one realistic trading day with: at least one vetoed debate, one filled trade, one closed trade, one tool failure, one stale heartbeat, several raw headlines, FinBERT results, Gemini summaries, and linked news briefs.

## Acceptance criteria

- [x] Historical acceptance at implementation time: the original Streamlit cockpit launched locally and every page rendered against seeded test data without needing live network calls.
- [x] `pytest tests/dashboard/test_queries.py tests/dashboard/test_read_models.py tests/dashboard/test_telegram_commands.py` passes.
- [x] The Watchlist page shows every tracked symbol with freshness badges, current position state, latest signal summary, and a clickable path to the most recent debate or event timeline.
- [x] The Signals page exposes the full technical, sentiment, and fundamentals payloads for a symbol and makes snapshot-to-snapshot changes obvious.
- [x] The News page shows raw headline data, FinBERT output, Gemini-generated output, and the final `NewsBrief` for the same `headline_id`.
- [x] The Lineage page can start from a `headline_id`, `brief_id`, `debate_id`, or `trade_id` and reconstruct the entire chain through signals, debate, and execution.
- [x] The Timeline page can reconstruct one complete trade lifecycle from trigger to exit using `system_events` plus linked debate/trade records.
- [x] The Health page marks a component stale when its heartbeat is older than the configured threshold and shows the last successful news ingest and last successful debate.
- [x] The Debates page pretty-prints nested tool calls, including the PNG thumbnail returned by `chart_vision`, and surfaces provider, latency, and cache-hit metadata.
- [x] `/status`, `/positions`, and `/health` return within 2 seconds against a test bot.
- [x] `/pause` followed by a simulated trigger produces zero new debates until `/resume`.
- [x] Unauthorized chat_id sending any command gets a silent drop (not an error reply; do not leak bot existence).
- [x] If `propagated_impacts` is absent, the News page still renders cleanly; if it exists, lineage from source brief to impacted symbols is visible.

## Verification notes

- Verified on April 13, 2026 with:
  - `uv run pytest`
  - `uv run pytest tests/dashboard/test_queries.py tests/dashboard/test_read_models.py tests/dashboard/test_telegram_commands.py -q`
  - `RUN_LIVE_API_TESTS=1 uv run pytest tests/dashboard/test_live_observability.py -q`
  - historical launch proof for the since-removed Streamlit cockpit
- The April 13, 2026 observability live smoke results were:
  - runtime observability smoke: passed
  - news observability smoke: passed
- The April 13, 2026 historical dashboard launch proof was:
  - seeded dashboard data loaded successfully
  - the local Streamlit server responded successfully on localhost before the UI was retired

## Reference
- [`PLAN.md`](../PLAN.md) § "Phase 7 — Observability"
- Streamlit multi-page: https://docs.streamlit.io/library/get-started/multipage-apps

## Out of scope
- Public hosting; dashboard binds to `127.0.0.1` only.
- Editing prompts, strategy params, or broker config from the dashboard.
- Replacing Telegram as the control channel; dashboard remains read-mostly.
- Raw log tailing as a primary data source; use structured SQLite events instead.
