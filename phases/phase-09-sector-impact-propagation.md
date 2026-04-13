# Phase 09 — Sector Impact Propagation

## Goal
Extend the news-trigger path so broad macro, geopolitical, commodity, rates, FX, and sector-level news can fan out into symbol-specific debate triggers even when the original headline does not mention a stock ticker directly. This phase is explicitly a later enhancement: it must preserve the direct symbol-news trigger from Phase 05 and add a second propagation layer on top of it.

## Depends on
- Phase 01 (news pipeline + `news_briefs`)
- Phase 05 (orchestrator trigger loop)

## Deliverables

```
src/
├── news/
│   ├── impact_propagation.py   # derive propagated symbol impacts from broad NewsBriefs
│   ├── sector_map.py           # curated theme -> symbol exposure map for the watchlist
│   └── __init__.py
├── execution/
│   └── orchestrator.py         # consumes propagated impacts as an additional debate trigger source
└── journal/
    └── sqlite_store.py         # persists propagated impacts in news.sqlite

tests/
├── news/
│   └── test_impact_propagation.py
├── execution/
│   └── test_orchestrator_propagation.py
└── fixtures/
    └── propagated_macro_briefs.json
```

## Schemas

```python
class PropagatedImpact(BaseModel):
    source_brief_id: str
    theme: Literal[
        "crude_up", "crude_down",
        "usd_inr_up", "usd_inr_down",
        "bond_yield_up", "bond_yield_down",
        "risk_on", "risk_off",
        "sector_regulatory", "sector_policy"
    ]
    symbol: str
    impact_direction: Literal["bullish", "bearish", "mixed"]
    confidence: float          # 0..1
    rationale: str
    generated_at: datetime
```

Persist these to a new `propagated_impacts` table in `news.sqlite`.

## Implementation steps

1. **Add a propagation layer after `NewsBrief` creation.**
   - Keep the existing direct symbol-matching pipeline unchanged.
   - Add `derive_impacts(brief, watchlist) -> list[PropagatedImpact]` in `impact_propagation.py`.
   - Only derive impacts from broad briefs where `event_type` or rationale implies macro / sector / commodity / regulatory spillover, or where the brief is materially important but mentions no tradable ticker directly.

2. **Create a curated exposure map.**
   - `sector_map.py` defines theme-level exposure for watchlist symbols using signed weights.
   - Example themes: crude, rupee, bond yields, RBI policy, sector regulation, global risk-on/risk-off.
   - The map must support mixed exposures where a stock is not cleanly bullish or bearish. Example: `RELIANCE` under `crude_up` is not always a pure positive; `IOC` / `BPCL` / `HPCL` may be negative under the same theme.
   - Only emit impacts for symbols currently present in the active watchlist.

3. **Throttle fan-out.**
   - Cap each source brief to the top 3 propagated symbols by absolute exposure × confidence.
   - Dedupe on `(source_brief_id, symbol)`.
   - Add a per-symbol cooldown so repeated macro headlines do not start debate storms every few minutes.

4. **Extend orchestrator triggers without breaking current behavior.**
   - Keep the existing direct news trigger from `news_briefs`.
   - Add a second trigger source: new `PropagatedImpact` rows with `confidence >= 0.6` and source brief `time_sensitivity in {"immediate", "intraday"}`.
   - When a propagated impact fires, build `DebateInput` for that symbol exactly as Phase 05 does today; do not create a separate debate code path.
   - Extend `triggered_by` to include `propagated_news` so the transcript records why the debate started.

5. **Keep explainability first-class.**
   - Every propagated debate must preserve the original `source_brief_id` and the propagation rationale.
   - The stored debate payload must make it obvious that the trigger came from a derived macro/sector impact rather than a direct ticker mention.

## Acceptance criteria

- [ ] `pytest tests/news/test_impact_propagation.py` passes:
  - A broad crude-spike brief with no ticker mention produces propagated impacts for oil-linked watchlist symbols.
  - `IOC` receives a bearish propagated impact under the configured `crude_up` theme when it is present in the watchlist.
  - Mixed-exposure names can be marked `mixed` and filtered out below the confidence threshold.
- [ ] `pytest tests/execution/test_orchestrator_propagation.py` passes:
  - Inserting one propagated-impact row triggers exactly one debate for the target symbol.
  - Re-inserting the same source brief for the same symbol within cooldown triggers zero additional debates.
  - A broad brief cannot fan out to more than 3 symbols in one pass.
- [ ] Existing direct symbol-news triggers from Phase 05 still behave exactly the same.
- [ ] A propagated debate stores `triggered_by="propagated_news"` plus the original source brief id and propagation rationale in the journal.

## Reference
- [`PLAN.md`](../PLAN.md) § "Phase 1 — Data + News Pipeline", § "Phase 4 — Execution + Paper Mode"

## Out of scope
- Full automatic sector ontology generation from LLMs. Start with a curated map.
- Replacing the direct symbol-mention filter from Phase 01.
- Multi-hop propagation (macro → sector ETF → peers → suppliers). One propagation hop only.
