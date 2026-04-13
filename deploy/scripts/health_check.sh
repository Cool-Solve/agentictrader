#!/bin/zsh
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
TRADES_DB="${TRADES_DB:-$ROOT_DIR/data/trades.sqlite}"
PYTHON_BIN="${PYTHON_BIN:-python3}"
HEARTBEAT_MAX_AGE_SECONDS="${HEARTBEAT_MAX_AGE_SECONDS:-300}"
HEALTHCHECK_SERVICES="${HEALTHCHECK_SERVICES:-orchestrator,news_poller,deep_pass_worker,dashboard_refresh}"
TRADER_LABEL="${TRADER_LABEL:-com.agentictrader.trader}"
NEWS_LABEL="${NEWS_LABEL:-com.agentictrader.news}"
DASHBOARD_LABEL="${DASHBOARD_LABEL:-com.agentictrader.dashboard}"
TELEGRAM_BOT_TOKEN="${TELEGRAM_BOT_TOKEN:-}"
TELEGRAM_CHAT_ID="${TELEGRAM_CHAT_ID:-}"

failures=()

check_launch_agent() {
  local label="$1"
  if ! launchctl print "gui/$(id -u)/${label}" >/dev/null 2>&1; then
    failures+=("launchd:${label}")
  fi
}

check_launch_agent "$TRADER_LABEL"
check_launch_agent "$NEWS_LABEL"
check_launch_agent "$DASHBOARD_LABEL"

if ! heartbeat_failure="$("$PYTHON_BIN" -c '
import sqlite3
import sys
from datetime import UTC, datetime

db_path, max_age, services = sys.argv[1], int(sys.argv[2]), [item for item in sys.argv[3].split(",") if item]
connection = sqlite3.connect(db_path)
connection.row_factory = sqlite3.Row
rows = {
    row["service"]: row["last_seen_at"]
    for row in connection.execute("SELECT service, last_seen_at FROM service_heartbeats").fetchall()
}
connection.close()
now = datetime.now(UTC)
for service in services:
    last_seen_at = rows.get(service)
    if last_seen_at is None:
        print(f"heartbeat:{service}:missing")
        sys.exit(1)
    seen_at = datetime.fromisoformat(str(last_seen_at).replace("Z", "+00:00"))
    if (now - seen_at).total_seconds() > max_age:
        print(f"heartbeat:{service}:stale")
        sys.exit(1)
' "$TRADES_DB" "$HEARTBEAT_MAX_AGE_SECONDS" "$HEALTHCHECK_SERVICES")"; then
  failures+=("$heartbeat_failure")
fi

if (( ${#failures[@]} > 0 )); then
  message="agentic-trader health check failed: ${failures[*]}"
  if [[ -n "$TELEGRAM_BOT_TOKEN" && -n "$TELEGRAM_CHAT_ID" ]]; then
    curl -fsS "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendMessage" \
      --data-urlencode "chat_id=${TELEGRAM_CHAT_ID}" \
      --data-urlencode "text=${message}" >/dev/null
  fi
  echo "$message"
  exit 1
fi

echo "agentic-trader health check passed"
