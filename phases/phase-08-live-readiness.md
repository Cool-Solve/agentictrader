# Phase 08 — Live Readiness

## Goal
Take the paper-mode system and make it production-ready for actual money. Local self-hosted deployment, static IP compliance, 2FA automation, canary rollout. This phase is mostly checklist + infra, not new code.

## Depends on
- Phase 05 (execution works in paper mode)
- Phase 06 (backtest parity ≤ 1%)
- Phase 07 (dashboard + Telegram control)

## Deliverables

```
deploy/
├── local-host/
│   ├── setup.md            # step-by-step machine provisioning
│   ├── services/           # systemd units or launchd plists
│   │   ├── com.agentictrader.trader.plist
│   │   ├── com.agentictrader.news.plist
│   │   └── com.agentictrader.dashboard.plist
│   └── network.md          # LAN/VPN/SSH-tunnel access notes if dashboard is remote
├── scripts/
│   ├── daily_2fa_refresh.py    # prints token-refresh URL + sends Telegram nudge
│   ├── health_check.sh         # cron every 5 min; Telegram alert if dead
│   └── canary.sh               # flips LIVE=true with ₹500 max exposure for one symbol
└── README.md                    # the go-live runbook
```

## Go-live checklist (each must be green before `LIVE=true`)

### Infra
- [ ] Local always-on machine provisioned for market hours reliability (preferred: Ubuntu 22.04 LTS on desktop / mini PC / home server).
- [ ] The already-solved static public IP verified from the local network before go-live.
- [ ] Trader, news pipeline, and dashboard services installed, enabled, and running via systemd or launchd.
- [ ] `health_check.sh` running from cron; tested by killing the process and confirming Telegram alert within 5 minutes.
- [ ] Dashboard NOT exposed to public internet — bind `127.0.0.1`, reach via VPN/SSH tunnel only.

### SEBI compliance
- [ ] The local public static IP whitelisted in Upstox Developer Console → My Apps → Static IP field.
- [ ] One test order (₹1 limit order far from market) placed and rejected cleanly → confirms API path works without IP error.
- [ ] Order count verified < 10/sec (we're a "Regular API User", not an "Algo Trader").

### Daily 2FA
- [ ] `daily_2fa_refresh.py` scheduled via cron at 07:30 IST.
- [x] Script sends Telegram message "Tap here to refresh Upstox token" with a generated URL.
- [x] Token file written atomically to `~/.upstox-token` with 600 permissions.
- [x] Orchestrator reads the refreshed token on each startup and on `UpstoxAuthError`.

### Paper-mode track record
- [ ] 30 consecutive trading sessions in paper mode recorded in the journal.
- [ ] Monthly P&L at least break-even AFTER costs (brokerage, STT, slippage).
- [ ] Sharpe > 0.5 over that window (not a high bar — but must be positive).
- [ ] Max drawdown < 5% of start equity.

### Kill-switch drills
- [x] 2% drawdown drill — agent halts, Telegram fires. Passed.
- [x] Budget-exhausted drill — monthly Anthropic spend simulated above ₹3500, degraded mode activates. Passed.
- [x] Network partition drill — simulate Upstox WebSocket drop for 60 seconds; orchestrator flattens positions via REST fallback. Passed.

### Canary rollout
- [x] `canary.sh` sets `LIVE=true` and `MAX_POSITION_INR=500` and `WATCHLIST=RELIANCE` only.
- [ ] Run canary for one full trading day. Review every fill manually.
- [ ] If canary is clean: lift the `MAX_POSITION_INR` cap and expand watchlist in stages (3 symbols → 10 → full list).
- [ ] Full rollout only after 5 clean canary days.

## Acceptance criteria (for ending this phase)

- [ ] Every checkbox above ticked.
- [x] `deploy/README.md` describes the full go-live runbook such that a third party could re-deploy from scratch.
- [ ] At least one real fill has printed a ledger row via the live path (the canary trade).
- [x] Rollback procedure documented: how to return to paper mode in under 60 seconds using the host OS's service manager.

## Verification notes

- Verified on April 13, 2026 with:
  - `uv run pytest tests/test_upstox_auth.py tests/execution/test_risk.py tests/execution/test_orchestrator.py tests/execution/test_readiness.py tests/deploy/test_phase8_scripts.py`
  - `uv run pytest tests/test_upstox_client.py`
  - `RUN_LIVE_API_TESTS=1 uv run pytest tests/test_live_integrations.py -m network -k 'upstox_positions_live_via_token_file or upstox_stream_ticks_live'` (`token_file` passed; `stream_ticks_live` skipped because no live tick arrived within 30 seconds)
- Static IP whitelisting remains an operator-managed prerequisite and was intentionally left out of repo automation for this phase pass.

## Reference
- [`PLAN.md`](../PLAN.md) § "Phase 7 — Live Readiness Checklist", § "SEBI April 2026 rules"

## Out of scope
- Multi-account / multi-strategy — single broker, single algo.
- High-frequency sub-second orders — we're "Regular API User", not Algo Trader.
- Anything that would require exchange-approved strategy IDs.
