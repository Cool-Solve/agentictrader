# Prompt Changelog — Paper-Money Test Phase

Chronological log of changes to the agent prompts under `src/agents/prompts/` during the paper-money test phase. Each entry records **what changed, why, and how we will judge whether it worked** so we can revert or iterate with evidence rather than vibes.

Entry format:

```
## YYYY-MM-DD — <short title>
- File(s): <paths>
- Symptom / motivating evidence:
- Change:
- Hypothesis:
- Success metric:
- Rollback: <git hash or inline diff>
```

---

## 2026-04-15 — Unblock HOLD-everything bias in portfolio + risk managers

**Files:**
- `src/agents/prompts/portfolio_manager.md`
- `src/agents/prompts/risk_manager.md`

**Symptom / motivating evidence:**
Query on `data/trades.sqlite` showed **33 of 33 completed debates returned `decision.action = "HOLD"`**. Breakdown:

- `risk_verdict.allowed` distribution across completed debates: `false = 75`, `true = 15` (risk manager rejecting ~83%).
- All 15 risk-allowed debates **still** ended in HOLD — so risk is not the only driver.
- `decision.confidence` crushed to the low end: max 0.55, median ~0.15, 89/92 values ≤ 0.35.
- Spot checks: WIPRO (`allowed=false`, confidence 0.15), UJJIVANSFB (`allowed=true`, confidence 0.35 → HOLD anyway), HINDZINC (risk LLM error → `allowed=false` → HOLD).

**Change — `portfolio_manager.md`:**

Before:
```
- If confidence is low or risk is not acceptable, choose HOLD with quantity 0.
- If the idea is not executable yet but deserves close follow-up, return HOLD with a structured `monitor_plan`.
```

After:
```
- Default to acting (BUY/SELL/SHORT/COVER) when the thesis and risk verdict both support it. HOLD is appropriate only when (a) the risk verdict explicitly disallows the trade with a binding reason, or (b) your own confidence is below 0.4 AND the bull/bear cases genuinely cancel out.
- Calibrate confidence honestly: assign >= 0.5 for any non-HOLD action; reserve < 0.4 for true coin-flips. Do not default to 0.15 out of caution.
- If risk is approved but you still prefer to wait, return HOLD with a structured `monitor_plan` rather than HOLD with no follow-up.
```

**Change — `risk_manager.md`:**

Before:
```
- Be conservative when evidence is mixed.
- State clearly whether risk allows the idea to proceed.
```

After:
```
- Approve the trade when risk is acceptable and within portfolio limits. Reject only when a specific binding constraint is present (correlation overload, imminent event risk, cash/size breach, volatility regime shift). "Mixed evidence" on the thesis alone is not a rejection reason — weighing conflicting signals is the analyst and researcher's job, not yours.
- State clearly whether risk allows the idea to proceed.
```

**Hypothesis:**

Two stacked biases force HOLD even on genuinely actionable ideas:

1. **Portfolio manager prompt** was an OR gate (`low confidence OR risk rejected → HOLD`) with no confidence threshold. The LLM self-assessed confidence as low almost unconditionally and HOLDed even when risk approved. Flipping to AND with an explicit floor should let risk-approved high-confidence ideas through.
2. **Risk manager prompt** told the LLM to "be conservative when evidence is mixed" with no counter-instruction. Intraday evidence is *always* mixed, so `allowed=false` became the default path. Scoping rejections to named binding constraints should raise the approval rate without making the risk layer reckless.

**Success metric (over next paper-trading session):**

- HOLD rate on `completed` debates drops below ~70% (from 100%).
- At least some BUY/SELL/SHORT/COVER decisions are produced.
- `decision.confidence` distribution spans 0.4–0.8 instead of collapsing to 0.15/0.35.
- Non-HOLD actions pass subsequent `RiskEngine.check()` without triggering new vetoes (i.e. the prompt loosening doesn't just shift the blockage downstream).
- No spike in obviously-bad trades on the paper book (e.g. buying into confirmed downtrends, ignoring event risk the risk manager previously caught).

Baseline query (run before resuming paper trading, and again after the session):

```sh
sqlite3 data/trades.sqlite "SELECT json_extract(payload,'\$.decision.action') AS action, COUNT(*)
  FROM debates
  WHERE json_extract(payload,'\$.status')='completed'
    AND created_at > datetime('now','-1 day')
  GROUP BY action;"
```

**Known un-fixed risks (deferred, may need follow-up entries):**

- Risk-manager LLM errors still fail-closed to `allowed=false` (e.g. HINDZINC `"empty LLM output"` → HOLD). Prompt change does not address this; would need a code change in the risk graph node.
- India VIX fetcher (`src/tools/nse.py:133`) throws `JSONDecodeError`, so every debate payload has `"vix": 0.0`. This weakens every analyst's macro input and may still depress confidence even after the prompt fix.

**Rollback:** revert commit touching the two prompt files — no code changes required.
