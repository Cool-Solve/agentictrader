# Phase 08 — Live Readiness

## Goal
Take the paper-mode system and make it production-ready for actual money. Cloud deployment, static IP compliance, 2FA automation, canary rollout. This phase is mostly checklist + infra, not new code.

## Depends on
- Phase 05 (execution works in paper mode)
- Phase 06 (backtest parity ≤ 1%)
- Phase 07 (dashboard + Telegram control)

## Deliverables

```
deploy/
├── oracle-cloud/
│   ├── setup.md            # step-by-step VM provisioning
│   ├── systemd/
│   │   ├── trader.service
│   │   └── dashboard.service
│   └── nginx.conf          # only if dashboard needs to be reachable over VPN
├── scripts/
│   ├── daily_2fa_refresh.py    # prints token-refresh URL + sends Telegram nudge
│   ├── health_check.sh         # cron every 5 min; Telegram alert if dead
│   └── canary.sh               # flips LIVE=true with ₹500 max exposure for one symbol
└── README.md                    # the go-live runbook
```

## Go-live checklist (each must be green before `LIVE=true`)

### Infra
- [ ] Oracle Cloud Free Tier ARM VM provisioned (Ubuntu 22.04, 4 OCPU, 24 GB RAM — free).
- [ ] **Reserved Public IP** attached to the VM's VNIC (not ephemeral).
- [ ] `trader.service` and `dashboard.service` installed, enabled, and running.
- [ ] `health_check.sh` running from cron; tested by killing the process and confirming Telegram alert within 5 minutes.
- [ ] Dashboard NOT exposed to public internet — bind `127.0.0.1`, reach via VPN/SSH tunnel only.

### SEBI compliance
- [ ] The reserved public IP whitelisted in Upstox Developer Console → My Apps → Static IP field.
- [ ] One test order (₹1 limit order far from market) placed and rejected cleanly → confirms API path works without IP error.
- [ ] Order count verified < 10/sec (we're a "Regular API User", not an "Algo Trader").

### Daily 2FA
- [ ] `daily_2fa_refresh.py` scheduled via cron at 07:30 IST.
- [ ] Script sends Telegram message "Tap here to refresh Upstox token" with a generated URL.
- [ ] Token file written atomically to `~/.upstox-token` with 600 permissions.
- [ ] Orchestrator reads the refreshed token on each startup and on `UpstoxAuthError`.

### Paper-mode track record
- [ ] 30 consecutive trading sessions in paper mode recorded in the journal.
- [ ] Monthly P&L at least break-even AFTER costs (brokerage, STT, slippage).
- [ ] Sharpe > 0.5 over that window (not a high bar — but must be positive).
- [ ] Max drawdown < 5% of start equity.

### Kill-switch drills
- [ ] 2% drawdown drill — agent halts, Telegram fires. Passed.
- [ ] Budget-exhausted drill — monthly Anthropic spend simulated above ₹3500, degraded mode activates. Passed.
- [ ] Network partition drill — simulate Upstox WebSocket drop for 60 seconds; orchestrator flattens positions via REST fallback. Passed.

### Canary rollout
- [ ] `canary.sh` sets `LIVE=true` and `MAX_POSITION_INR=500` and `WATCHLIST=RELIANCE` only.
- [ ] Run canary for one full trading day. Review every fill manually.
- [ ] If canary is clean: lift the `MAX_POSITION_INR` cap and expand watchlist in stages (3 symbols → 10 → full list).
- [ ] Full rollout only after 5 clean canary days.

## Acceptance criteria (for ending this phase)

- [ ] Every checkbox above ticked.
- [ ] `deploy/README.md` describes the full go-live runbook such that a third party could re-deploy from scratch.
- [ ] At least one real fill has printed a ledger row via the live path (the canary trade).
- [ ] Rollback procedure documented: how to return to paper mode in under 60 seconds (`systemctl set-environment LIVE=false && systemctl restart trader`).

## Reference
- [`PLAN.md`](../PLAN.md) § "Phase 7 — Live Readiness Checklist", § "SEBI April 2026 rules"
- Oracle Cloud Free Tier: https://www.oracle.com/cloud/free/

## Out of scope
- Multi-account / multi-strategy — single broker, single algo.
- High-frequency sub-second orders — we're "Regular API User", not Algo Trader.
- Anything that would require exchange-approved strategy IDs.
