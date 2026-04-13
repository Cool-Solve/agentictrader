# Phase 08 Go-Live Runbook

This directory contains the repo-owned parts of live readiness for a local macOS host.

## Contents

- `local-host/setup.md`: host provisioning, launchd install, cron wiring, rollback.
- `local-host/network.md`: dashboard access and tunnel guidance.
- `local-host/services/`: launchd plists for the trader, news pipeline, and Dashboard v2 service.
- `scripts/daily_2fa_refresh.py`: prints the Upstox refresh URL, optionally sends it to Telegram, and can exchange a returned auth code into `~/.upstox-token`.
- `scripts/health_check.sh`: checks launchd + heartbeat freshness and alerts Telegram on failure.
- `scripts/canary.sh`: starts a live canary with `LIVE=true`, `CANARY=true`, `WATCHLIST=RELIANCE`, and `MAX_POSITION_INR=500`.

Before loading the dashboard launch agent, build the frontend once:

`cd dashboard_v2/frontend && npm ci && npm run build`

The steady-state local deployment expects three long-running processes:

- `com.agentictrader.trader`: execution orchestrator
- `com.agentictrader.news`: RSS + Marketaux ingest and deep-pass worker
- `com.agentictrader.dashboard`: Dashboard v2 API + static frontend

## Daily 2FA Flow

1. Run `uv run python deploy/scripts/daily_2fa_refresh.py`.
2. Tap the Telegram link or open the printed URL.
3. Complete the Upstox approval flow and copy the returned `code`.
4. Exchange it:
   `uv run python deploy/scripts/daily_2fa_refresh.py --skip-telegram --exchange-code "<code>"`
5. Confirm `~/.upstox-token` exists with mode `600`.

## Canary Flow

1. Keep `.env` at `LIVE=false` and `CANARY=false` during normal paper operation.
2. Start the canary from the repo root:
   `deploy/scripts/canary.sh`
3. Review fills in Dashboard v2, the SQLite journal, and the Telegram feed.
4. If anything looks wrong, stop the process and follow the rollback steps in `local-host/setup.md`.
