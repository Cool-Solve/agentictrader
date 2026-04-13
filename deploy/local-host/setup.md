# Local Host Setup

1. Clone the repo onto the always-on Mac and run `uv sync`.
2. Copy `.env.example` to `.env`.
3. Keep `DASHBOARD_V2_HOST=127.0.0.1`, `DASHBOARD_V2_PORT=8000`, `CANARY=false`, and `LIVE=false` in the steady-state config.
4. Confirm `UPSTOX_ACCESS_TOKEN_FILE` points at `~/.upstox-token`.
5. Build the dashboard frontend:
   `cd dashboard_v2/frontend && npm ci && npm run build`
6. Create log directories:
   `mkdir -p data/logs ~/Library/LaunchAgents`
7. Replace `{{REPO_ROOT}}` in all three plist files with the absolute repo path.
8. Install the launch agents:
   `cp deploy/local-host/services/com.agentictrader.trader.plist ~/Library/LaunchAgents/`
   `cp deploy/local-host/services/com.agentictrader.news.plist ~/Library/LaunchAgents/`
   `cp deploy/local-host/services/com.agentictrader.dashboard.plist ~/Library/LaunchAgents/`
9. Load them:
   `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.agentictrader.trader.plist`
   `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.agentictrader.news.plist`
   `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.agentictrader.dashboard.plist`
10. Verify all three services:
   `launchctl print gui/$(id -u)/com.agentictrader.trader`
   `launchctl print gui/$(id -u)/com.agentictrader.news`
   `launchctl print gui/$(id -u)/com.agentictrader.dashboard`
11. Schedule the daily 2FA and health checks in `crontab -e`:
    `30 7 * * 1-5 cd {{REPO_ROOT}} && uv run python deploy/scripts/daily_2fa_refresh.py`
    `*/5 * * * 1-5 cd {{REPO_ROOT}} && deploy/scripts/health_check.sh`

## Rollback

To revert to paper mode in under a minute:

1. Stop the live canary session: `pkill -f "src.execution.orchestrator --broker live"` or `launchctl kickstart -k gui/$(id -u)/com.agentictrader.trader` after setting `LIVE=false`.
2. Set `LIVE=false` and `CANARY=false` in `.env`.
3. Restart the steady-state trader launch agent:
   `launchctl kickstart -k gui/$(id -u)/com.agentictrader.trader`
