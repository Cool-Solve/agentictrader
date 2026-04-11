# Phase 05 — Execution + Paper Mode

## Goal
Close the loop: turn a `TradeDecision` from Phase 04 into an actual order (paper by default, Upstox-live gated). Build the orchestrator that wakes up the debate on real events. Enforce the kill-switches from the cost model.

## Depends on
- Phase 04 (produces `TradeDecision`)

## Deliverables

```
src/
├── execution/
│   ├── __init__.py
│   ├── paper.py            # PaperBroker — in-memory fills with slippage + brokerage
│   ├── upstox_live.py      # Live order placement (disabled by default)
│   ├── risk.py             # pre-trade and continuous risk checks, kill-switch
│   └── orchestrator.py     # main event loop: wakes debate on triggers
└── notifications/
    ├── __init__.py
    └── telegram.py         # async post function + formatted trade card

tests/execution/
├── test_paper.py
├── test_risk.py
├── test_orchestrator.py
└── fixtures/
    └── trade_decision_buy.json
```

Add deps: `python-telegram-bot`.

## Schemas

```python
class Fill(BaseModel):
    symbol: str
    side: Literal["BUY","SELL","SHORT","COVER"]
    quantity: int
    price: float
    brokerage: float
    timestamp: datetime
    mode: Literal["paper","live"]
    debate_id: str

class RiskVeto(BaseModel):
    reason: str
    rule: Literal["max_daily_loss","max_positions","stop_loss_missing",
                  "correlation_cap","budget_exhausted","event_window","vix_regime"]
```

## Implementation steps

1. **`paper.py`** — `PaperBroker`:
   - in-memory positions + cash; persisted to SQLite after each fill
   - slippage model: `fill_price = decision.entry_price * (1 + sign(side) * 0.0005)` (5 bps) for liquid Nifty50; double for mid/small caps
   - brokerage: ₹20 flat/order (match Upstox); STT, stamp duty, GST approximated in one `costs()` helper
   - `place(decision) -> Fill`; `mark_to_market(symbol, last_price)`; `flatten_all()`
2. **`upstox_live.py`** — identical public interface to `PaperBroker` so the orchestrator doesn't care which mode it's in. Guarded: the class body raises `RuntimeError("LIVE disabled")` unless `settings.LIVE is True`.
3. **`risk.py`** — `check(decision, portfolio) -> RiskVeto | None`. Rules:
   - `max_daily_loss`: absolute P&L < -2% of start-of-day equity
   - `max_positions`: no more than 5 concurrent
   - `stop_loss_missing`: decision without an SL is always vetoed
   - `correlation_cap`: call `correlation_check` tool; veto if > 0.7 against existing book
   - `event_window`: veto trades in the 15 min before/after a `high-impact` row from `economic_calendar`
   - `vix_regime`: refuse new mean-reversion entries if India VIX > 20
   - `budget_exhausted`: monthly Anthropic spend > ₹3500 → degrade to rules-only
4. **`orchestrator.py`** — the main loop:
   - Async triggers:
     - **News trigger**: new row in `news_briefs` with `time_sensitivity in {immediate, intraday}` and a watchlist symbol.
     - **Indicator trigger**: technical worker emits a MACD cross or VWAP flip for a watchlist symbol.
     - **Risk trigger**: open position hits 80% of its stop-loss distance.
   - On trigger: build `DebateInput` from latest signals → call `graph.run(state)` → `risk.check(decision)` → if no veto, `broker.place(decision)` → `telegram.post(fill)` → journal everything.
   - Hard cap: `max 30 debates/day`. Increment counter before starting each debate.
   - Open positions are checked every minute against stop-loss / target; deterministic exits skip the debate and fire directly.
5. **`telegram.py`** — formatted message: header "🟢 BUY RELIANCE 10 @ ₹2847.50", body with stop/target/confidence, footer link (local) to the debate transcript id.

## Acceptance criteria

- [ ] `pytest tests/execution/test_paper.py` — buy → mark to market → sell reproduces expected P&L after costs; concurrent positions tracked correctly.
- [ ] `pytest tests/execution/test_risk.py` — each of the 7 rules vetoes when it should and passes when it shouldn't. Parametrized.
- [ ] `pytest tests/execution/test_orchestrator.py` — injecting a fake news brief into the fixture DB triggers exactly one debate run and one paper fill. Injecting a 31st trigger on the same day is refused.
- [ ] Kill-switch drill: `python -m src.execution.drill --drawdown 0.02` — simulates a 2% portfolio drawdown mid-session and asserts `orchestrator` halts new debates and fires a Telegram alert.
- [ ] `LIVE=true` without `CANARY=true` in env refuses to start the orchestrator with a loud error.

## Reference
- [`PLAN.md`](../PLAN.md) § "Phase 4 — Execution + Paper Mode", § "Cost kill-switches"

## Out of scope
- Backtesting the whole orchestrator → Phase 06.
- Dashboard → Phase 07.
- Live trading on full watchlist → Phase 08 (canary first).
