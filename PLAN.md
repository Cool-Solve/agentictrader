# Agentic Day Trading Tool — Personal, NSE/BSE, Mostly-Free Stack

## Context

Bala (Bangalore) wants a personal day-trading agent for Indian equities (NSE/BSE) that reasons over market data *and* news, running first in paper-trading mode. He already has Upstox (the best free Indian broker API — free execution + free real-time WebSocket data + free historical candles). Goal: keep infrastructure as close to ₹0/month as possible while giving the agent top-tier reasoning. The agent combines three signal sources: (1) news/sentiment via LLM, (2) classical technical indicators, and (3) a multi-agent "debate" layer (TradingAgents-style) where specialist personas vote before a trade is placed.

**LLM stack (explicit decision):**
- **Claude Sonnet 4.6 (1M context) via the Anthropic API** powers the entire *agentic flow* — bull analyst, bear analyst, researcher, risk manager, portfolio manager. Chosen for the best tool-calling + reasoning quality available. No free tier; expected ~₹1,500–2,500/month with prompt caching (see cost model below).
- **Gemini 3.1 Pro via Google AI Studio / Vertex** powers *news processing* — deep sentiment, entity extraction, event classification, and summarization of headlines → structured briefs the Sonnet agents consume. Gemini 3.1 Pro's free tier is tight (~50 RPD), so we use it as the **second pass** after a cheap FinBERT filter (Tier A) trims the firehose to the ~30–60 headlines/day that actually matter.
- **Groq Llama 3.3** remains for ultra-cheap deterministic parsing and the risk-manager's rule checks (free, 14.4k RPD).

**Key constraint — SEBI April 2026 rules:** Retail API trading now requires a static IP whitelisted in the Upstox Developer Console. The static-IP issue is now solved locally, so we do **not** need a cloud VPS just for compliance. We will run the system on a **local always-on machine** (desktop / mini PC / home server) and whitelist that public static IP in Upstox. Under 10 orders/sec keeps us in the "Regular API User" bucket, so we don't need exchange-approved strategy IDs. The only recurring manual step is completing Upstox's daily 2FA once every 24h to mint a fresh access token.

---

## Architecture

```
┌──────────────────────────────────────────────────────────────────┐
│                   Orchestrator (LangGraph)                       │
│   state: market snapshot, news briefs, positions, transcript     │
└──────────────────────────────────────────────────────────────────┘
      │                    │                       │
      ▼                    ▼                       ▼
┌──────────┐      ┌──────────────────────┐   ┌──────────────────┐
│ Market   │      │   News Pipeline      │   │   Technical      │
│ Data     │      │                      │   │   Indicators     │
│ Agent    │      │  RSS+Marketaux       │   │   Agent          │
│ (Upstox) │      │    │                 │   │ (pandas-ta)      │
│          │      │    ▼                 │   │                  │
│          │      │  FinBERT filter      │   │                  │
│          │      │    │                 │   │                  │
│          │      │    ▼                 │   │                  │
│          │      │  Gemini 3.1 Pro      │   │                  │
│          │      │  (deep pass →        │   │                  │
│          │      │   structured brief)  │   │                  │
└──────────┘      └──────────────────────┘   └──────────────────┘
      │                    │                       │
      └──────────┬─────────┴───────────────────────┘
                 ▼
   ┌──────────────────────────────────────┐
   │  Debate Layer — Claude Sonnet 4.6    │
   │  (1M ctx, with prompt caching)       │
   │  ┌────────────┐  ┌────────────┐      │
   │  │ Bull       │  │ Bear       │      │
   │  │ Analyst    │  │ Analyst    │      │
   │  └─────┬──────┘  └─────┬──────┘      │
   │        ▼               ▼              │
   │  ┌──────────────────────────┐         │
   │  │       Researcher         │         │
   │  └─────────────┬────────────┘         │
   │                ▼                      │
   │  ┌──────────────────────────┐         │
   │  │     Risk Manager         │         │
   │  │  (+ Gemini/Sonnet repair)│         │
   │  └─────────────┬────────────┘         │
   │                ▼                      │
   │  ┌──────────────────────────┐         │
   │  │    Portfolio Manager     │         │
   │  └─────────────┬────────────┘         │
   └────────────────┼──────────────────────┘
                    ▼
        ┌──────────────────────┐
        │  Executor            │
        │  (paper → Upstox     │
        │   live when ready)   │
        └──────────────────────┘
                 │
                 ▼
        ┌──────────────────────┐
        │  Journal + Telegram  │
        │  + Qdrant memory     │
        └──────────────────────┘

Tools (callable by any Sonnet node via LangGraph ToolNode):
  NSE: options_chain, pcr, fii_dii, delivery%, vix, corporate_actions, sector_heatmap
  Macro: global_cues, economic_calendar, earnings_calendar
  Intel: memory.recall, chart_vision (Gemini 3.1 Pro), quick_backtest,
         web_search, code_interpreter, correlation_check
  Social (optional): reddit_sentiment, google_trends
```

---

## The Stack

Everything is free except the two LLM layers, which are intentionally chosen for quality over cost.

| Layer            | Choice                          | Cost                                                |
|------------------|---------------------------------|-----------------------------------------------------|
| Broker + data    | **Upstox API** (`upstox-python`) | ₹0 — free API, free real-time WebSocket, free historical OHLC |
| News feeds       | **Moneycontrol + Livemint RSS** (personal use only, per ToS) + **Marketaux** free tier (100 req/day) | ₹0 |
| News filter (Tier A) | **FinBERT** (`ProsusAI/finbert`) via HuggingFace — local CPU classifier | ₹0 — trims 100s of headlines/day to ~30–60 material ones |
| News deep-pass (Tier B) | **Gemini 3.1 Pro** (Google AI Studio free 50 RPD; overflow via Vertex paid) | ₹0 on normal days; ~₹300–500/mo worst case on busy-news days |
| Agentic reasoning | **Claude Sonnet 4.6 (1M ctx)** via Anthropic API — drives bull/bear/researcher/risk/PM debate | ~₹1,500–2,500/mo (see cost model) |
| Utility LLM       | **Groq Llama 3.3** — deterministic parsing, JSON enforcement, ultra-fast routing (14.4k RPD free) | ₹0 |
| Embeddings        | **Gemini `text-embedding-004`** (free) → Qdrant vector memory | ₹0 |
| Agent orchestration | **LangGraph** (state machine + tool node) | ₹0, OSS |
| Technical indicators | **pandas-ta** (no TA-Lib C deps) | ₹0, OSS |
| Backtesting      | **VectorBT** for strategy search; **NautilusTrader** for live-parity pre-live backtests | ₹0, OSS |
| Journaling / UI  | **SQLite + Streamlit** dashboard | ₹0 |
| Notifications    | **Telegram bot** | ₹0 |
| Host             | **Local always-on machine** (desktop / mini PC / home server) with the already-solved static public IP | ₹0 incremental if existing hardware is used |

### Cost Model

Anthropic has **no free tier**. New accounts get ~$5 one-time credit, then pay-as-you-go. Rough monthly estimate for personal day-trading use:

**Assumptions:**
- ~20 trading days/month
- ~20 debate cycles per trading day (one every 15–20 min of active market hours, only on real events)
- Each debate cycle touches 5 Sonnet nodes (bull, bear, researcher, risk, PM)
- Average per Sonnet call: ~2.5K input tokens + ~500 output tokens
- **Prompt caching enabled** on the system prompts and the market-state blob → ~60% input cost reduction

**Monthly Sonnet math:**
- 20 days × 20 cycles × 5 nodes = 2,000 Sonnet calls
- Input: 2,000 × 2.5K = 5M tokens → with caching effective ~2M → at $3/M = **~$6**
- Output: 2,000 × 500 = 1M tokens → at $15/M = **$15**
- **Total Sonnet ≈ $21/mo ≈ ₹1,750/mo**

**Monthly Gemini 3.1 Pro math:**
- Normal day: ~30 material headlines pass FinBERT → 30 deep-pass calls → fits in 50 RPD free tier → **₹0**
- Busy day (earnings season, RBI policy, budget): ~100 headlines → overflow ~50 calls × 3K input / 500 output ≈ cheap, estimate **₹20–40/busy day × ~5 days/mo ≈ ₹100–200/mo**

**Other paid items:** none. All data, hosting, embeddings, orchestration, and backtest infra remain ₹0.

**Total expected: ~₹1,800–2,500/mo (~$22–30/mo)** — roughly the price of one bad coffee habit, for a system running professional-grade LLMs on your trades. Compare to a single losing intraday trade and this is a rounding error.

**Cost kill-switches built into the code:**
1. Hard cap of 8 tool calls per debate cycle (enforced by ToolRouter).
2. Hard cap of 30 debate cycles per trading day (enforced by Orchestrator).
3. Daily spend counter — reads Anthropic usage via their API once per hour; if month-to-date > ₹3,500, agent auto-halts debates and falls back to deterministic rules-only mode until next billing cycle.
4. Prompt caching enabled on every Sonnet call via `cache_control` blocks on the system prompt and static portions of the state.

---

## Advanced Tools the Agent Can Call

In LangGraph, any of these is registered as a **tool** (typed function call) that the analyst/researcher LLMs can invoke on demand. The agent decides *when* to reach for which tool based on its prompt; we don't have to hand-wire every lookup into the hot path. All of these are free.

### Tier A — Indian-market microstructure (biggest alpha on NSE)

| Tool | What it gives the agent | Why it helps | Free source |
|---|---|---|---|
| **`options_chain(symbol)`** | Full strike ladder, OI per strike, IV, Greeks | In NSE, OI unwind and Max Pain often *lead* price by minutes. A bullish setup with heavy call-side OI being written short is a red flag. | `nselib` (primary), `jugaad-data` (fallback) |
| **`put_call_ratio(symbol or index)`** | PCR (OI-based and volume-based) | PCR < 0.7 = retail overly bullish (contra signal); > 1.3 = fearful (often bottom). Classic Indian-market filter. | Derived from options_chain |
| **`fii_dii_flows(date)`** | Daily FII + DII cash and F&O activity + participant-wise OI (Client/DII/FII/Pro) | FIIs drive ~60% of Nifty moves. A day with -₹3000 Cr FII selling biases the whole session bearish regardless of individual setups. Participant-wise OI reveals *positioning*, not just flows. | `nselib` |
| **`delivery_percentage(symbol, date)`** | % of volume that resulted in delivery vs intraday squaring (`securityWiseDP` field from NSE quote) | A breakout on 45% delivery is real buying; same breakout on 12% delivery is intraday speculation and often fades. | `nselib` `nse_quote()` or NSE daily bhavcopy CSV |
| **`india_vix()`** | Current VIX, today's change, 5-day trend | Volatility regime gate. Agent can refuse to enter mean-reversion trades when VIX > 20. | `nselib` `nse_quote("INDIA VIX")` |
| **`corporate_actions(symbol)`** | Upcoming splits, dividends, bonus, board meetings, earnings dates | Don't get caught long into an ex-div date or surprise board meeting. | `nselib` `nse_events()` + `nse_results()` |
| **`bulk_block_deals(date)`** | Large institutional block and bulk trades disclosed to NSE | When a mutual fund unloads 50 lakh shares of a midcap, it shows up here before price fully reacts. Under-used retail edge. | `nselib` `nse_bulkdeal()` + `nse_blockdeal()` |

### Tier B — Macro & global context

| Tool | What it gives | Why it helps | Free source |
|---|---|---|---|
| **`global_cues()`** | GIFT Nifty, Dow futures, Nasdaq futures, WTI crude, Brent, USD/INR, 10Y US yields | Pre-open & intraday directional bias. GIFT Nifty gap > 0.5% is the single biggest predictor of Nifty's first 15 min. | `yfinance` (tickers `YM=F`, `CL=F`, `USDINR=X`, etc.) |
| **`economic_calendar(window)`** | Upcoming RBI / Fed / CPI / GDP / jobs releases with estimate, actual, impact | Don't trade into a scheduled high-impact print. Agent auto-pauses 15 min before RBI policy. | **Finnhub** free tier (60 req/min, India supported) |
| **`earnings_calendar(watchlist)`** | Upcoming board meetings & result dates for Indian companies | Earnings-day moves are 2–3× normal range. Either trade them intentionally or stay out. | `nselib` `nse_events()` |
| **`sector_heatmap()`** | Today's %-change by NSE sector index (Nifty IT, Bank, Auto, Pharma, FMCG…) | Forces the agent to trade *with* sector rotation, not against it. Long HDFC Bank when Nifty Bank is red is usually a bad idea. | NSE sector indices via `nselib` |

### Tier C — Agent intelligence upgrades (the really fun ones)

| Tool | What it gives | Why it helps | Free source |
|---|---|---|---|
| **`memory.recall(query, filters)`** | RAG over a vector store of past trades + past news + past debate transcripts | Lets the portfolio manager ask *"show me the last 5 times I traded a reversal on HDFC Bank with VIX > 18 — how did they play out?"* Turns the bot into a learning system over time. | **Qdrant free cloud (1GB, permanent)**; embeddings from Gemini `text-embedding-004` (free) |
| **`chart_vision(symbol, timeframe)`** | Renders mplfinance candlestick chart → sends PNG to Gemini 3.1 Pro multimodal → returns pattern description ("descending triangle breaking down, volume expansion at breakdown") | Complements pandas-ta's numeric signals with "what a human chartist would see." Sonnet agents call this as a tool; 90-second result cache prevents repeat calls on the same symbol. | `mplfinance` + Gemini 3.1 Pro |
| **`quick_backtest(strategy_params, symbol, lookback)`** | On-demand vectorbt backtest of the exact signal the agent is about to act on, over the last 3–6 months | Before placing a trade, the portfolio manager can *verify* that this specific setup has positive expectancy on recent history. Killer feature for catching prompt-driven hallucinations. | `vectorbt` (local) |
| **`web_search(query)`** | Live web result via Google AI Scraper MCP (or Tavily/Serper free tier) | When an unfamiliar headline breaks ("IREDA receives RBI show-cause"), the agent can *ask* "what does this mean for the stock?" instead of guessing. | Google AI Scraper MCP (already configured!) / Tavily free tier (1k searches/mo) |
| **`code_interpreter(python_code)`** | Sandboxed Python execution on a filtered subset of libs (pandas, numpy, pandas-ta) | Lets the agent write ad-hoc analysis — e.g., *"compute rolling correlation of RELIANCE vs CRUDEOIL over last 60 days"* — without us pre-coding every possible question. | Local `restricted-python` runner, or **E2B** free tier (~100 sandbox-hours/mo) |
| **`correlation_check(new_position, current_book)`** | Pearson correlation of the candidate vs every open position over last 30 days | Prevents the agent from piling into 4 "different" longs that are really the same bank-sector trade. Kills a common LLM-agent failure mode. | Pure numpy on Upstox candles |

### Tier D — Social & alt-data (lower priority, add if time permits)

| Tool | What it gives | Why it helps | Free source |
|---|---|---|---|
| **`reddit_sentiment(symbol)`** | Last 24h of r/IndianStockMarket + r/StockMarketIndia mentions with FinBERT sentiment | Retail euphoria / capitulation signal. Use as a contra indicator near extremes. | `PRAW` (Python Reddit API, free with account) |
| **`google_trends(symbol)`** | Search interest trajectory over last 30 days | Proxy for retail attention. Spike in "how to buy [stock]" usually marks a local top. | `pytrends` (unofficial, free) |
| **`moneycontrol_forum(symbol)`** | Latest posts from MC message board | Indian-specific retail chatter that WSB-style tools miss. | scrape RSS (personal use only) |

### How the tools plug into the agent graph

```
┌────────────────────────────────────────────────────────────────┐
│              Tool Router (LangGraph ToolNode)                  │
│  Every analyst / researcher node can call any tool by name.    │
│  Results feed back into the shared state for downstream nodes. │
└────────────────────────────────────────────────────────────────┘
          ▲                  ▲                  ▲
          │                  │                  │
┌─────────┴────────┐ ┌───────┴────────┐ ┌───────┴────────┐
│ Bull / Bear      │ │ Researcher     │ │ Risk Manager   │
│ Analysts         │ │                │ │                │
│                  │ │                │ │                │
│ Likes: technical,│ │ Likes: web     │ │ Likes:         │
│ options_chain,   │ │ search,        │ │ correlation,   │
│ chart_vision,    │ │ memory.recall, │ │ india_vix,     │
│ pcr, delivery%,  │ │ economic_cal,  │ │ fii_dii,       │
│ quick_backtest   │ │ earnings_cal   │ │ quick_backtest │
└──────────────────┘ └────────────────┘ └────────────────┘
```

Each tool call is logged with its inputs and outputs to the journal — crucial for post-mortem ("why did the agent buy here? let me see what tools it looked at").

### Rate-limit & budget plan for tools

- **Claude Sonnet 4.6** (paid): hard-capped at 30 debate cycles / day × 5 nodes ≈ 150 Sonnet calls/day. Prompt caching halves input cost. See Cost Model above.
- **Gemini 3.1 Pro** (free 50 RPD / paid overflow): news deep-pass + chart_vision. Cache all chart_vision results for 90 seconds so repeated analyst calls on the same symbol share one call.
- **Groq Llama 3.3** (14.4k req/day free): JSON repair, web_search summarization, code_interpreter output parsing, risk pre-flight. Effectively unlimited for our scale.
- **Gemini `text-embedding-004`** (free): embed new headlines + debate transcripts once on write; zero runtime cost.
- **Finnhub** (60 req/min free): cache economic calendar results for the whole trading day on first call.
- **nsepython / NSE scrapes**: cache options chain snapshots every 3 min, FII/DII once per day, delivery % once post-market.
- **Qdrant cloud**: 1GB fits ~300k text embeddings — a year of news and past trades comfortably.

### Why not just give the agent all the tools and let it figure it out?

Two guardrails worth building:

1. **Tool budget per debate cycle.** Cap any single trade decision at ~8 tool calls total, or the bill-free tiers will burn out on a bad day. Cheap deterministic tools (technical, delivery%) are always pre-computed; expensive ones (chart_vision, web_search, quick_backtest) are LLM-discretionary.
2. **Typed tool returns.** Every tool returns a small structured object (pydantic) with score + evidence + freshness timestamp. Prevents the LLM from hallucinating "the PCR was 1.4" when the real call was never made.

---

### Why not reuse the whole frameworks wholesale?

- **TradingAgents (TauricResearch, ~8.9k ★)** — borrow its *prompt templates and debate structure* but not its execution layer (it's US-market centric). We'll port its analyst/researcher/risk/portfolio prompt graph onto LangGraph + Upstox.
- **FinRobot / FinGPT** — too heavy for a personal rig (FinGPT wants A100-class GPU). We use their prompt patterns and FinBERT for the sentiment task.
- **Qlib (Microsoft, ~40k ★)** — great for ML alpha research but overkill for day 1. Noted as a later upgrade path if/when technical signals become ML-driven.
- **FinMem** — its memory layering (working vs long-term) is a good pattern to steal for the journal, but no code reuse on day 1.

---

## Implementation Phases

### Phase 0 — Bootstrap (half day)
- Project scaffold `~/agentic-trader/`: `pyproject.toml`, `src/`, `tests/`, `data/`, `.env`.
- Create Upstox app, store API key + access token in `.env`.
- API keys: **Anthropic** (paid — add $10 credit to start), **Google AI Studio** (free, for Gemini 3.1 Pro + embeddings), **Groq** (free), **Marketaux** (free), **Finnhub** (free), **Qdrant Cloud** (free 1GB).
- Create a Telegram bot via BotFather for notifications.
- Create `src/llm/clients.py` with three singletons: `sonnet` (Anthropic), `gemini_pro` (Google), `groq` (Groq) — each wrapped with automatic retry + rate-limit awareness + usage accounting.

### Phase 1 — Data + News Pipeline (2 days)
- `src/data/upstox_client.py`: wrapper around `upstox-python` for (a) historical candles (1m/5m/15m/1d), (b) WebSocket live ticks, (c) account/positions.
- `src/data/news_feed.py`: RSS poller (`feedparser`) for Moneycontrol + Livemint markets feeds, deduped by URL hash, stored in SQLite.
- `src/data/marketaux_client.py`: pull sentiment-tagged news for the watchlist (Nifty 50 + user favourites).
- `src/news/pipeline.py` — the **two-stage news processor**:
  1. **FinBERT filter** (local CPU): classifies every incoming headline as positive / negative / neutral with a confidence score. Keeps only headlines where `|sentiment| > 0.6` AND a watchlist ticker is mentioned. Cheap, instant, runs on every headline.
  2. **Gemini 3.1 Pro deep pass**: structured extraction from the filtered headlines. Prompt returns `{tickers, event_type, direction, magnitude, time_sensitivity, rationale, counter_considerations}`. This is what the Sonnet agents actually read; they never see raw headlines.
  3. Deep-pass results written to `news.sqlite` and upserted to Qdrant as vectors for later RAG.
- Unit tests use recorded RSS + canned LLM responses so CI stays offline.

### Phase 2 — Signal Workers (2–3 days)
- `src/signals/technical.py`: compute RSI/MACD/EMA crossovers/VWAP/ATR on rolling windows using `pandas-ta`. Exposes a `score(symbol) -> TechnicalView`.
- `src/signals/sentiment.py`: aggregates the Gemini 3.1 Pro deep-pass results from Phase 1 into a per-ticker time-weighted score over the last N minutes. Exposes `score(symbol) -> SentimentView`.
- `src/signals/fundamentals.py` (lightweight stub): read basic metrics from Upstox instrument endpoint. Placeholder for later expansion.

### Phase 3 — Advanced Tools (2–3 days)
Every tool from the "Advanced Tools" section is built as a typed function under `src/tools/` with a single uniform interface:
```python
class ToolResult(BaseModel):
    name: str
    value: Any
    evidence: list[str]
    timestamp: datetime
```
- `src/tools/nse.py`: `options_chain`, `put_call_ratio`, `fii_dii_flows`, `delivery_percentage`, `india_vix`, `corporate_actions`, `sector_heatmap`, `bulk_block_deals` — **primary path uses `nselib`, fallback to `jugaad-data` on exception** (wrapped in a `@with_nse_fallback` decorator). All responses cached on disk (3-min TTL for options chain, 24h for FII/DII / corporate events).
- `src/tools/macro.py`: `global_cues` (yfinance), `economic_calendar` (Finnhub), `earnings_calendar` (nsepython).
- `src/tools/memory.py`: Qdrant-backed `memory.recall` + `memory.upsert`; embedder = Gemini `text-embedding-004` free.
- `src/tools/vision.py`: `chart_vision` — renders mplfinance candles and calls Gemini Flash multimodal.
- `src/tools/backtest_lite.py`: `quick_backtest` — thin vectorbt wrapper returning expectancy + win rate + max DD.
- `src/tools/web.py`: `web_search` via the already-configured Google AI Scraper MCP (fallback: Tavily).
- `src/tools/code.py`: `code_interpreter` — restricted-python sandbox with pandas/numpy/pandas-ta whitelisted.
- `src/tools/risk_lenses.py`: `correlation_check`, `position_heat`.
- `src/tools/social.py` (Tier D, optional): `reddit_sentiment`, `google_trends`.
- Each tool has fixture-based unit tests so CI runs offline.

### Phase 4 — Multi-Agent Debate (2–3 days)
- `src/agents/graph.py`: LangGraph state machine. **Every reasoning node is Claude Sonnet 4.6.** Each node is a typed `ChatAnthropic` invocation with its own system prompt, its own tool subset, and `cache_control` on the system prompt for prompt caching.
  1. `analyst_bull` — long case. Tools: technical, sentiment, options_chain, chart_vision, pcr, delivery%, quick_backtest.
  2. `analyst_bear` — short/avoid case. Same tool set.
  3. `researcher` — adjudicates using news briefs + external context. Tools: web_search, memory.recall, economic_calendar, earnings_calendar.
  4. `risk_manager` — rules + lenses. Tools: correlation_check, india_vix, fii_dii_flows, position_heat, quick_backtest.
  5. `portfolio_manager` — final BUY / SELL / HOLD decision with size. Gets all analyst outputs + the risk verdict.
- **Model routing (final):**
  - **Claude Sonnet 4.6** — all 5 agentic nodes above. Heavy tool-calling, structured JSON outputs.
  - **Gemini 3.1 Pro** — news deep-pass (Phase 1) AND `chart_vision` tool (multimodal candlestick reading). Sonnet agents call chart_vision as a tool; internally it dispatches to Gemini 3.1 Pro.
  - **Gemini or Sonnet repair path** — Phase 04 uses Gemini when available, with Sonnet fallback, to repair malformed structured outputs and to keep the risk-manager preflight cheap.
  - **Gemini `text-embedding-004`** — all vector embeddings for Qdrant memory.
- Prompt templates ported from TradingAgents repo, Indian-market-tuned. Each system prompt is stored as a static file under `src/agents/prompts/` and versioned so prompt-cache hits are deterministic.
- **Tool budget:** hard cap of 8 tool calls per debate cycle; the 4 cheap deterministic tools (technical, sentiment, india_vix, sector_heatmap) are pre-computed and injected into state, not counted against the budget.
- **Debate budget:** hard cap of 30 debate cycles per trading day (see cost-model kill-switch).
- Debate transcript **and every tool call** persisted to SQLite for later review.

### Phase 5 — Execution + Paper Mode (1–2 days)
- Implemented on April 13, 2026.
- `src/execution/paper.py`: in-memory broker that simulates fills with slippage, brokerage, and approximated charges, persists trades/positions to SQLite, and supports deterministic exits plus mark-to-market updates.
- `src/execution/upstox_live.py`: sandbox + live order adapter. Safe sandbox order-placement tests use `UPSTOX_SANDBOX_ACCESS_TOKEN`; real live order placement remains gated behind both `LIVE=true` and `CANARY=true`.
- `src/execution/risk.py`: kill-switches for max daily loss, max positions, mandatory stop losses, correlation caps, event windows, India VIX mean-reversion vetoes, and monthly Anthropic budget exhaustion. Budget exhaustion now halts new entries while deterministic exits and alerts stay active.
- `src/execution/orchestrator.py`: news, indicator, and risk triggers; debate-input assembly from live signals plus current portfolio state; 30 debates/day cap; deterministic stop/target exits; and Telegram notifications.
- `src/execution/drill.py`: drawdown drill CLI that confirms the drawdown kill-switch halts new entry attempts and emits an alert.
- Verified on April 13, 2026 with `uv run pytest`, `uv run pytest tests/execution`, and `RUN_LIVE_API_TESTS=1 uv run pytest tests/execution/test_live_execution.py -m network`.

### Phase 6 — Backtest & Tune (ongoing)
- Implemented on April 13, 2026.
- `src/backtest/data_loader.py`: real Upstox historical loader with local caching plus `force_refresh` support for live-network verification.
- `src/backtest/vectorbt_harness.py`: bounded live historical parameter sweep for RSI / MACD / ATR configurations with ranked metrics output.
- `src/backtest/nautilus_harness.py`: bounded replay harness that reuses the live graph and paper broker with optional real-LangGraph execution via `--live-llm`.
- `tests/backtest/test_vectorbt_harness.py` and `tests/backtest/test_nautilus_harness.py`: opt-in `@pytest.mark.network` coverage for the live sweep and bounded replay paths.

### Phase 7 — Observability (1 day)
- Implemented on April 13, 2026.
- The original Streamlit operator cockpit shipped in this phase and was removed on April 13, 2026 after Dashboard v2 became the only supported UI.
- `src/dashboard/queries.py`, `src/dashboard/state.py`, `src/dashboard/snapshot_refresh.py`, and `src/dashboard/seed.py`: shared SQLite read models, fixtures, and snapshot refresh helpers that still back Dashboard v2 and Telegram command handlers.
- `src/notifications/telegram_commands.py`: `/status`, `/positions`, `/health`, `/last_debate`, `/pause`, `/resume`, and `/kill` handlers that reuse the same query layer as the dashboard.
- `src/journal/sqlite_store.py`: `system_events`, `service_heartbeats`, `portfolio_snapshots`, `signal_snapshots`, and `news_analysis_runs` extend SQLite into the single source of truth for observability.
- Verified on April 13, 2026 with `uv run pytest`, `RUN_LIVE_API_TESTS=1 uv run pytest tests/dashboard/test_live_observability.py -q`, and a `cd dashboard_v2/frontend && npm run build && uv run python -m dashboard_v2` launch.

### Phase 8 — Live Readiness Checklist (before ever flipping `LIVE=true`)
- [ ] Local always-on machine prepared for trading hours uptime; bot running as a systemd or launchd-managed service.
- [ ] The local public static IP whitelisted in Upstox Developer Console → My Apps → Static IP.
- [ ] Daily 2FA token-refresh script scheduled (cron + Telegram nudge when it's time to approve on mobile).
- [ ] 30 consecutive sessions of paper-mode profit (or at least break-even after costs).
- [x] Kill-switch drill: inject a synthetic 2% drawdown and confirm the agent halts new trades and Telegram fires.
- [ ] `LIVE=true` flipped for one tiny symbol with ₹500 max exposure as a canary before unleashing full watchlist.
- Repo-confirmed on April 13, 2026: token-file auth reload, budget and network-partition drills, canary launch script, paper-readiness report, and the macOS launchd go-live runbook under `deploy/`.

### Phase 9 — Sector Impact Propagation (future extension)
- Add a post-brief propagation layer so macro and sector news can trigger debates for affected watchlist symbols even when the original headline names no stock explicitly.
- Start from the existing `NewsBrief` output and derive `PropagatedImpact` rows using a curated theme map: crude, USD/INR, yields, RBI policy, sector regulation, and broad risk-on / risk-off.
- Fan out only to active watchlist symbols, cap each source brief to the top 3 propagated names, and add cooldown / dedupe so the orchestrator does not create debate storms.
- This is intentionally a later extension rather than part of the current Phase 05 path: the current execution/orchestrator work should keep shipping on direct symbol triggers first.

---

## File / Directory Layout

```
~/agentic-trader/
├── pyproject.toml
├── .env.example
├── README.md
├── src/
│   ├── data/
│   │   ├── upstox_client.py
│   │   ├── news_feed.py
│   │   └── marketaux_client.py
│   ├── signals/
│   │   ├── technical.py
│   │   ├── sentiment.py
│   │   └── fundamentals.py
│   ├── llm/
│   │   ├── clients.py       # sonnet, gemini_pro, groq singletons + retry + usage accounting
│   │   └── caching.py       # Anthropic prompt-cache helpers
│   ├── news/
│   │   └── pipeline.py      # FinBERT filter → Gemini 3.1 Pro deep pass → SQLite + Qdrant
│   ├── agents/
│   │   ├── graph.py         # LangGraph: all 5 nodes use Sonnet 4.6
│   │   ├── prompts/         # versioned static system prompts (cache-friendly)
│   │   └── llm_router.py    # routes tool dispatches across sonnet / gemini_pro / groq
│   ├── tools/
│   │   ├── base.py          # ToolResult, registry, budget enforcement
│   │   ├── nse.py           # options_chain, pcr, fii_dii, delivery%, vix, sectors
│   │   ├── macro.py         # global_cues, economic_calendar, earnings_calendar
│   │   ├── memory.py        # Qdrant RAG recall/upsert
│   │   ├── vision.py        # chart_vision (mplfinance + Gemini multimodal)
│   │   ├── backtest_lite.py # quick_backtest (vectorbt thin wrapper)
│   │   ├── web.py           # web_search via Google AI Scraper MCP
│   │   ├── code.py          # restricted-python sandbox
│   │   ├── risk_lenses.py   # correlation_check, position_heat
│   │   └── social.py        # reddit_sentiment, google_trends (optional)
│   ├── execution/
│   │   ├── paper.py
│   │   ├── upstox_live.py
│   │   └── risk.py
│   ├── backtest/
│   │   ├── vectorbt_harness.py
│   │   └── nautilus_harness.py
│   ├── dashboard/
│   │   └── app.py
│   └── journal/
│       └── sqlite_store.py
├── data/
│   ├── trades.sqlite
│   └── news.sqlite
└── tests/
```

---

## Critical OSS Repos to Study / Reuse

| Repo | Use |
|---|---|
| `TauricResearch/TradingAgents` | Port analyst/researcher/risk/PM prompts and debate graph structure |
| `ProsusAI/finBERT` | Sentiment model — used directly via HuggingFace |
| `AI4Finance-Foundation/FinGPT` | Reference for sentiment-aggregation patterns; not run locally |
| `microsoft/qlib` | Future ML alpha research; not day-1 |
| `pipiku915/FinMem-LLM-StockTrading` | Memory-layer pattern reference for the journal |
| `nautechsystems/nautilus_trader` | Pre-live backtest harness with live-parity guarantees |
| `polakowo/vectorbt` (free) | Fast parameter sweep in research notebooks |
| `upstox/upstox-python` | Official broker SDK |
| `langchain-ai/langgraph` | Agent orchestration state machine |
| `twopirllc/pandas-ta` | Technical indicators without TA-Lib's C headache |
| **`nselib`** (PyPI, v2.4.4 Mar 2026 — actively maintained) | **Primary** NSE data source: options chain, OI, FII/DII, delivery %, India VIX, corporate events, bulk/block deals, participant-wise OI |
| **`jugaad-py/jugaad-data`** (active) | **Fallback** NSE lib with built-in caching — used when nselib rate-limits or breaks on a schema change |
| ~~`aeron7/nsepython`~~ | **NOT used** — last major release May 2025, falling behind NSE's website changes. Listed here only so we don't accidentally depend on it. |
| `ranaroussi/yfinance` | Global cues (GIFT Nifty proxy, Dow futures, crude, USD/INR) |
| `finnhubio/Finnhub-API` | India economic calendar (free 60 req/min) |
| `qdrant/qdrant-client` | Vector memory (1GB free cloud, permanent) |
| `matplotlib/mplfinance` | Candlestick chart rendering for chart_vision tool |
| `e2b-dev/E2B` (optional) | Hosted sandbox for code_interpreter if we outgrow restricted-python |
| `praw-dev/praw` | Reddit API wrapper (optional Tier D) |

---

## Verification

1. **Unit layer:** `pytest tests/` — deterministic tests on fixture candles and news snippets (no network).
2. **Integration layer:** `python -m src.main --paper --symbols RELIANCE,HDFCBANK --duration 1h` — runs the full loop against live Upstox data but paper executor. Confirm trades appear in SQLite and Telegram.
3. **Dashboard:** `cd dashboard_v2/frontend && npm run build && uv run python -m dashboard_v2` — visually confirm positions, P&L, and debate transcripts render.
4. **Backtest parity:** Run the same strategy through `vectorbt_harness.py` and `nautilus_harness.py` on the same 3-month window; equity curves should match within slippage tolerance (~1%). Divergence means the live loop has logic the backtest doesn't.
5. **Kill-switch drill:** Force-feed a synthetic 2% drawdown into paper mode; verify the agent halts new trades and Telegram fires an alert.
6. **Tool-use smoke test:** `python -m src.tools.smoke` — calls every registered tool once against live data and prints the `ToolResult` payload. Any tool returning `None` or raising gets flagged before it ever hits a debate cycle.
7. **Budget enforcement:** Run a debate against a mocked LLM that tries to call 20 tools in one cycle; confirm the tool router refuses calls past the cap of 8 and logs the rejection.

---

## Open questions for a follow-up session (not blockers)

- Watchlist scope: Nifty 50 only, or a wider universe?
- Holding period: intraday-only (square off before 3:15pm) or allow overnight swings?
- Size of virtual portfolio for paper mode (affects realism of risk caps).
