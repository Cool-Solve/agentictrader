# Phase 04 — Multi-Agent Debate (Claude Sonnet 4.6)

## Goal
Wire the five-persona debate graph in LangGraph, each node backed by Claude Sonnet 4.6 with prompt caching, each node holding a restricted subset of the Phase 03 tool registry. End of phase: given a `DebateInput`, the system produces a typed `TradeDecision` plus a full, journaled transcript.

## Depends on
- Phase 02 (signal views) — feeds the initial state
- Phase 03 (tool registry) — nodes call tools

## Deliverables

```
src/agents/
├── __init__.py
├── graph.py               # LangGraph state machine, 5 nodes + ToolNode
├── state.py               # DebateState, DebateInput, TradeDecision pydantic models
├── llm_router.py          # dispatches tool internals plus Gemini/Sonnet repair paths
└── prompts/
    ├── __init__.py
    ├── _shared.md         # cache-anchor system-prompt preamble shared by all nodes
    ├── bull_analyst.md
    ├── bear_analyst.md
    ├── researcher.md
    ├── risk_manager.md
    └── portfolio_manager.md

tests/agents/
├── fixtures/
│   ├── state_pre_debate.json
│   └── canned_sonnet_responses.json
├── test_graph_flow.py
├── test_prompt_cache.py
├── test_decision_schema.py
└── test_live_graph.py

pyproject.toml
.env.example
src/config.py
src/data/upstox_client.py
src/journal/sqlite_store.py
README.md
docs/TESTING.md
ROADMAP.md
```

Add deps: `langgraph`, `langchain-anthropic`.

## Schemas (`src/agents/state.py`)

```python
class DebateInput(BaseModel):
    symbol: str
    technical: TechnicalView
    sentiment: SentimentView
    fundamentals: FundamentalsView
    positions: list[Position]
    cash: float
    vix: float
    fii_dii_today: FiiDii
    global_cues: GlobalCues
    triggered_by: Literal["news", "indicator", "risk_check", "manual"]

class DebateState(DebateInput):
    bull_case: str | None = None
    bear_case: str | None = None
    researcher_notes: str | None = None
    risk_verdict: RiskVerdict | None = None
    decision: TradeDecision | None = None
    tool_calls: list[ToolResult] = []

class TradeDecision(BaseModel):
    action: Literal["BUY", "SELL", "SHORT", "COVER", "HOLD"]
    symbol: str
    quantity: int
    entry_price: float
    stop_loss: float
    target: float
    confidence: float         # 0..1
    reasoning: str
    dissenting_view: str      # what the losing side said
    debate_id: str
```

## Node wiring

| Node | Model | Allowed tools | System prompt |
|---|---|---|---|
| `analyst_bull` | Sonnet 4.6 | technical, sentiment, options_chain, put_call_ratio, delivery_percentage, chart_vision, quick_backtest | `bull_analyst.md` |
| `analyst_bear` | Sonnet 4.6 | (same as bull) | `bear_analyst.md` |
| `researcher` | Sonnet 4.6 | web_search, memory.recall, economic_calendar, earnings_calendar, corporate_actions | `researcher.md` |
| `risk_manager` | Sonnet 4.6 | correlation_check, position_heat, india_vix, fii_dii_flows, quick_backtest | `risk_manager.md` |
| `portfolio_manager` | Sonnet 4.6 | (no tools — sees all prior outputs) | `portfolio_manager.md` |

Graph topology: `(bull || bear) → researcher → risk_manager → portfolio_manager`. `(bull || bear)` run in parallel.

## Implementation steps

1. **Prompt files.** Each `*.md` prompt starts with the shared preamble from `_shared.md` (same bytes every call → prompt-cache hit). Use Indian-market-specific language (Nifty, Bank Nifty, SEBI, FII/DII, delivery %, STT, lot sizes).
2. **`llm_router.py`** — one function `run_node(node_name, state, allowed_tools) -> node_output` that:
   - builds the Sonnet message list (system prompt with `cache_control`, conversation state as user message)
   - registers the allowed tools with Sonnet's `tools` parameter
   - loops through tool-use blocks, dispatching to `ToolRegistry.call` until the model emits a final assistant message
   - JSON-validates the final message against the node's output schema; on failure, invoke Gemini for repair and fall back to Sonnet repair if Gemini is unavailable
3. **`graph.py`** — LangGraph `StateGraph[DebateState]`:
   - nodes: `bull`, `bear`, `researcher`, `risk`, `pm`
   - edges: `START → (bull, bear) → researcher → risk → pm → END`
   - after each node, persist the updated state to `debates` table
4. **Budget enforcement.** Orchestrator-side, before starting a debate: increment a per-day debate counter; if > 30, refuse and log.
5. **Journal.** Full transcript + every tool call goes to SQLite. Also embed the transcript summary into Qdrant `debates` collection via `memory.upsert` so future `memory.recall` calls can find it.

## Acceptance criteria

- [x] `pytest tests/agents/test_graph_flow.py` — runs the whole graph against `state_pre_debate.json` with `canned_sonnet_responses.json` stubbing every Sonnet call; asserts the final `TradeDecision` matches the expected `BUY RELIANCE qty=10 stop=2830 target=2890`.
- [x] `pytest tests/agents/test_prompt_cache.py` — inspects the Anthropic request payload; asserts `cache_control` blocks are present on the shared preamble and unchanged across node invocations.
- [x] `pytest tests/agents/test_decision_schema.py` — malformed Sonnet output triggers Gemini-or-Sonnet repair; repaired output validates.
- [x] `python -m src.agents.graph --dry-run --symbol RELIANCE` runs the graph end-to-end against live data (hits real Sonnet API) and prints the `TradeDecision`. Budget counter increments by 1.
- [x] Bull and Bear nodes run in parallel (assert via timing on the first concurrent Sonnet call span, not the full graph wall clock).

## Verification notes

- Verified on April 13, 2026 with:
  - `uv run pytest`
  - `RUN_LIVE_API_TESTS=1 uv run pytest tests/agents/test_live_graph.py -m network`
  - `uv run python -m src.agents.graph --dry-run --symbol RELIANCE`
- The live network smoke uses a reduced tool subset for repeatability while still exercising real Upstox account loading, real Sonnet node calls, SQLite debate persistence, and the daily debate-budget increment.
- The April 13, 2026 CLI dry-run returned a real `HOLD RELIANCE qty=0` decision because the loaded account cash was negative and the debate stack judged the setup too risky.

## Reference
- [`PLAN.md`](../PLAN.md) § "Phase 3 — Multi-Agent Debate", § "How the tools plug into the agent graph", § "Cost Model"
- LangGraph: https://langchain-ai.github.io/langgraph/
- Anthropic prompt caching: https://docs.anthropic.com/en/docs/build-with-claude/prompt-caching
- Upstream inspiration (do **not** copy wholesale): https://github.com/TauricResearch/TradingAgents

## Out of scope
- Actually placing an order → Phase 05.
- Triggering debates from events → Phase 05 (the orchestrator loop).
- Dashboard rendering of debate transcripts → Phase 07.
