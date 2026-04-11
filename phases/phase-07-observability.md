# Phase 07 — Observability

## Goal
Make the system inspectable without touching code. Streamlit dashboard shows open positions, P&L, recent debate transcripts, and tool-call heatmap. Telegram bot posts every trade proposal, fill, and alert. SQLite remains the single source of truth.

## Depends on
- Phase 05 (execution writes fills + journal to SQLite)

## Deliverables

```
src/dashboard/
├── __init__.py
├── app.py                 # Streamlit entry
├── components/
│   ├── positions.py
│   ├── pnl_chart.py
│   ├── debate_viewer.py
│   └── tool_heatmap.py
└── queries.py             # SQLite → DataFrame readers, all dashboard data lives here

src/notifications/
└── telegram_commands.py   # bot command handlers: /status, /positions, /pause, /resume

tests/dashboard/
└── test_queries.py
```

Add deps: `streamlit`, `plotly`.

## Pages / sections

1. **Overview** — start-of-day equity, current equity, day P&L, open positions count, debates used today / 30, monthly spend so far.
2. **Positions** — table with mark-to-market, unrealized P&L, age, stop-loss distance.
3. **Trades** — chronological list of fills, click to expand → linked debate transcript.
4. **Debate viewer** — pick a `debate_id` → render the bull case, bear case, researcher notes, risk verdict, PM decision, and the full list of tool calls with inputs + outputs.
5. **Tool heatmap** — last 24h of tool calls, grouped by tool name, colored by error rate. Makes it obvious when `nselib` is being rate-limited and jugaad-data is taking over.
6. **News briefs** — searchable table of recent `NewsBrief` rows.

## Telegram commands

- `/status` — equity, day P&L, positions count, budget remaining
- `/positions` — markdown table of open positions
- `/last_debate` — formatted last debate decision + top reasoning points
- `/pause` — set `orchestrator.paused = true`
- `/resume` — clear pause
- `/kill` — flatten all positions and halt

Authorization: reject any message whose `chat_id` != `settings.TELEGRAM_OWNER_CHAT_ID`.

## Implementation steps

1. **`queries.py`** — every dashboard read goes through functions here (`get_positions()`, `get_debates(limit=50)`, `get_debate_detail(id)`, `get_tool_calls(since)`, `get_news(limit=100)`). No ORM; plain SQL + pandas.
2. **`app.py`** — Streamlit multi-page app. Sidebar: date picker + symbol filter. Main: one tab per page above.
3. **`telegram_commands.py`** — long-polling bot that runs in the orchestrator process (shares event loop). Each command is ≤ 30 lines.

## Acceptance criteria

- [ ] `streamlit run src/dashboard/app.py` launches; every page renders with seeded test data (use the paper-mode journal from Phase 05's tests).
- [ ] `pytest tests/dashboard/test_queries.py` passes — each query function tested with a fixture SQLite file.
- [ ] `/status` and `/positions` commands return within 2 seconds against a test bot.
- [ ] `/pause` followed by a simulated trigger produces zero new debates until `/resume`.
- [ ] Unauthorized chat_id sending any command gets a silent drop (not an error reply — don't leak existence).
- [ ] Debate viewer correctly pretty-prints nested tool calls including the PNG thumbnail returned by `chart_vision`.

## Reference
- [`PLAN.md`](../PLAN.md) § "Phase 6 — Observability"
- Streamlit multi-page: https://docs.streamlit.io/library/get-started/multipage-apps

## Out of scope
- Any write operation from the dashboard (it's read-only; Telegram is for control).
- Public hosting — dashboard binds to `127.0.0.1` only.
