# Phase 10 — Dashboard v2 (React Real-Time Operator Cockpit)

## Goal
Replace the Streamlit dashboard (Phase 07) with a React-based local app that shows pipeline stages live as they happen, supports interactive watchlist management and manual debate triggers, and serves as the primary operating interface. The legacy Streamlit UI has now been removed.

## Depends on
- Phase 07 (Observability — SQLite journal tables, queries.py, state.py)
- Phase 05 (Execution — orchestrator with pause/resume/kill/process_manual)

## Deliverables

```
dashboard_v2/
├── __init__.py
├── __main__.py                     # `uv run python -m dashboard_v2` launcher
├── server/
│   ├── __init__.py
│   ├── main.py                     # FastAPI app + lifespan (EventBus startup)
│   ├── deps.py                     # DB connection dependency injection
│   ├── realtime.py                 # EventBus: polls SQLite every 2s → SSE broadcast
│   └── routers/
│       ├── __init__.py
│       ├── overview.py             # GET /api/overview
│       ├── watchlist.py            # GET/POST/DELETE /api/watchlist
│       ├── signals.py              # GET /api/signals/{symbol}
│       ├── portfolio.py            # GET /api/portfolio
│       ├── news.py                 # GET /api/news
│       ├── debates.py              # GET /api/debates, POST /api/debates/trigger
│       ├── lineage.py              # GET /api/lineage
│       ├── timeline.py             # GET /api/timeline
│       ├── health.py               # GET /api/health
│       ├── tools.py                # GET /api/tools
│       ├── control.py              # POST /api/control/pause|resume|kill
│       └── events.py               # GET /api/events/stream (SSE)
└── frontend/
    ├── package.json
    ├── vite.config.ts
    ├── tsconfig.json
    ├── index.html
    └── src/
        ├── main.tsx                # React Query + Router providers
        ├── router.tsx              # All routes
        ├── index.css               # Tailwind + custom theme
        ├── api/
        │   ├── client.ts           # Typed fetch wrapper
        │   ├── hooks.ts            # React Query hooks per endpoint
        │   ├── mutations.ts        # useMutation hooks for CRUD + controls
        │   └── sse.ts              # EventSource wrapper with auto-reconnect
        ├── types/
        │   └── index.ts            # TS interfaces mirroring Pydantic models
        ├── stores/
        │   └── realtimeStore.ts    # Zustand: SSE → React Query cache invalidation
        ├── layouts/
        │   └── DashboardLayout.tsx # Sidebar nav + controls + LiveIndicator
        ├── pages/
        │   ├── OverviewPage.tsx    # KPI cards, equity, heartbeats
        │   ├── WatchlistPage.tsx   # God-view table + Add Symbol + Trigger Debate
        │   ├── SignalsPage.tsx     # Symbol selector, 3-column signal breakdown
        │   ├── PortfolioPage.tsx   # Summary, positions table, equity curve
        │   ├── NewsPage.tsx        # 3-section feed with pipeline stepper per card
        │   ├── DebatesPage.tsx     # Summary table, scope toggle
        │   ├── DebateDetailPage.tsx# 5-stage stepper + tool calls
        │   ├── LineagePage.tsx     # Chain trace: headline → brief → debate → trade
        │   ├── TimelinePage.tsx    # Filterable event stream
        │   ├── HealthPage.tsx      # Heartbeat cards + alert/error tables
        │   └── ToolsPage.tsx       # Tool metrics table
        └── components/
            ├── KpiCard.tsx
            ├── StatusBadge.tsx
            ├── LiveIndicator.tsx   # Pulsing dot for SSE connection health
            └── ConfirmDialog.tsx   # Reusable modal for destructive actions

Supporting updates:
- pyproject.toml              # Added fastapi, uvicorn, sse-starlette
- src/config.py               # Added DASHBOARD_V2_HOST, DASHBOARD_V2_PORT
```

## Architecture

```
React Frontend (Vite + React 19 + TypeScript + Tailwind)
  │  React Query (REST)  ◄──  Zustand  ◄──  EventSource (SSE)
  │                                          /api/events/stream
  ▼
FastAPI Backend (http://127.0.0.1:8000)
  │  /api/*  REST  ───► src/dashboard/queries.py (reused, zero duplication)
  │  /api/events/stream  ───► EventBus (polls SQLite every 2s)
  │  /api/control/*  ───► system_events table (orchestrator picks up)
  │  /api/watchlist CRUD  ───► data/watchlist_overrides.json
  │  Static files mount  ───► dashboard_v2/frontend/dist/
  ▼
SQLite (trades.sqlite + news.sqlite) — existing schema, zero changes
```

## Design rules

1. **Reuse the existing query layer.** Every REST endpoint wraps a function from `src/dashboard/queries.py`. No SQL duplication.
2. **SSE for real-time, REST for mutations.** The EventBus polls 8 SQLite tables every 2s and broadcasts typed events. The frontend merges SSE events into React Query cache via Zustand.
3. **No SQLite schema changes.** The dashboard reads existing tables only.
4. **Single dashboard surface.** `dashboard_v2` is the only supported operator UI. The shared `src/dashboard/*` query and snapshot helpers remain as backend utilities.
5. **Localhost only.** CORS restricted to 127.0.0.1. No public hosting.
6. **Confirmations for destructive actions.** Kill requires typing "KILL". Debate trigger requires confirmation. Pause/Resume are instant.

## Implementation steps

### Step 1 — Foundation (backend + frontend scaffold)
- [x] Add `fastapi`, `uvicorn`, `sse-starlette` to `pyproject.toml`.
- [x] Add `DASHBOARD_V2_HOST`, `DASHBOARD_V2_PORT` to `src/config.py`.
- [x] Create `dashboard_v2/server/main.py` with FastAPI app, CORS, static file mount.
- [x] Create `dashboard_v2/server/deps.py` with DB connection dependency.
- [x] Create all 10 read-only routers wrapping `queries.py` functions.
- [x] Scaffold React app with Vite + React 19 + TypeScript.
- [x] Install Tailwind CSS 4, React Router v7, TanStack React Query v5, Zustand, Recharts.
- [x] Set up `DashboardLayout` with sidebar navigation.
- [x] Set up `router.tsx` with all routes.
- [x] Create typed API client and React Query hooks.

### Step 2 — All pages with real data
- [x] OverviewPage — KPI cards, heartbeat status, last news timestamp.
- [x] WatchlistPage — full table with scores, freshness, position, links.
- [x] SignalsPage — symbol selector, 3-column signal panels, previous snapshot.
- [x] PortfolioPage — summary cards, positions table, equity curve chart.
- [x] NewsPage — 3-section layout (Actionable/Processing/Filtered), pipeline stepper per card.
- [x] DebatesPage — summary table with decision badges, confidence, reasoning links.
- [x] DebateDetailPage — 5-stage vertical stepper, decision summary, tool call drilldown.
- [x] LineagePage — query-param-driven chain trace from headline to trade.
- [x] TimelinePage — filterable event stream with symbol/type/level dropdowns.
- [x] HealthPage — heartbeat cards per service, alert/error/fallback tables.
- [x] ToolsPage — tool metrics table with calls, errors, cache hits, latency, providers.

### Step 3 — Real-time SSE
- [x] Create `EventBus` in `realtime.py` — background poller for 8 tables.
- [x] Create SSE endpoint at `GET /api/events/stream` using `sse-starlette`.
- [x] Start EventBus in FastAPI lifespan context manager.
- [x] Create frontend `SSEClient` with typed event parsing and auto-reconnect.
- [x] Create Zustand `realtimeStore` that invalidates React Query caches on events.
- [x] Add `LiveIndicator` component (pulsing green/red dot) to sidebar.

### Step 4 — Mutations
- [x] Watchlist CRUD — `POST /api/watchlist/symbols`, `DELETE /api/watchlist/symbols/{symbol}`.
- [x] Watchlist persistence via `data/watchlist_overrides.json`.
- [x] Manual debate trigger — `POST /api/debates/trigger` writes event to `system_events`.
- [x] Operator controls — `POST /api/control/pause|resume|kill` write command events.
- [x] Frontend: "Add Symbol" dialog on WatchlistPage.
- [x] Frontend: "Trigger Debate" button per watchlist row with confirmation.
- [x] Frontend: Pause/Resume buttons in sidebar.
- [x] Frontend: Kill Switch with "type KILL to confirm" dialog.
- [x] `ConfirmDialog` component with optional text-match confirmation.

### Step 5 — Polish (future)
- [ ] Code-split pages with `React.lazy()` for smaller initial bundle.
- [ ] Loading skeleton components for all pages.
- [ ] Error boundary components.
- [ ] Dark/light mode toggle.
- [ ] Responsive layout for tablet screens.
- [ ] `make dashboard-v2` / `make dashboard-v2-build` targets.

## How to run

**Development (hot reload):**
```bash
# Terminal 1: API server with reload
uv run python -m dashboard_v2

# Terminal 2: Vite dev server (proxies /api to :8000)
cd dashboard_v2/frontend && npm run dev
```
Open http://127.0.0.1:5173

**Production (single server):**
```bash
cd dashboard_v2/frontend && npm run build
uv run python -m dashboard_v2
```
Open http://127.0.0.1:8000

## Acceptance criteria

- [x] `uv run python -m dashboard_v2` starts the API server on port 8000.
- [x] All 10 read endpoints return valid JSON from seeded SQLite data.
- [x] `GET /api/events/stream` streams SSE events as database rows change.
- [x] Frontend builds with zero TypeScript errors and renders all 10 pages.
- [x] Built frontend is served from FastAPI at `http://127.0.0.1:8000/`.
- [x] Watchlist CRUD: add a symbol via POST, see it in GET, remove it via DELETE.
- [x] Manual debate trigger: POST writes event to `system_events`.
- [x] Pause/Resume/Kill: POST endpoints write command events.
- [x] WatchlistPage shows Add Symbol dialog, Trigger Debate confirmation, remove button.
- [x] Sidebar shows Pause/Resume buttons and Kill Switch with confirmation dialog.
- [x] LiveIndicator shows SSE connection status (green when connected, red when disconnected).
- [x] Legacy Streamlit entrypoints, views, and components are removed; `dashboard_v2` is the only supported dashboard surface.
- [ ] (Future) Code-splitting reduces initial JS bundle below 500KB.

## SSE event types

| Event Name | Source Table | When |
|---|---|---|
| `system_event` | `system_events` | New row inserted |
| `news_raw` | `news_raw` | New headline ingested |
| `news_analysis_run` | `news_analysis_runs` | FinBERT or Gemini stage complete |
| `news_brief` | `news_briefs` | Structured brief stored |
| `debate_update` | `debates` | Debate payload changed (new transcript entry) |
| `portfolio_snapshot` | `portfolio_snapshots` | New snapshot recorded |
| `signal_update` | `signal_snapshots` | Signal refreshed for a symbol |
| `heartbeat` | `service_heartbeats` | Service health updated |

## Reference
- [`PLAN.md`](../PLAN.md) § "Phase 7 — Observability" (original Streamlit dashboard)
- [Phase 07](./phase-07-observability.md) (existing Streamlit dashboard this replaces)
- FastAPI docs: https://fastapi.tiangolo.com/
- Vite: https://vite.dev/
- sse-starlette: https://github.com/sysid/sse-starlette

## Out of scope
- Public hosting; dashboard binds to `127.0.0.1` only.
- Running the orchestrator in-process with FastAPI (future — currently writes command events for orchestrator to poll).
- Mobile-optimized layout (desktop-first).
- Authentication (single-user local tool).
