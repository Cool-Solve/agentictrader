#!/bin/zsh
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT_DIR"

CANARY_SYMBOL="${CANARY_SYMBOL:-RELIANCE}"
CANARY_MAX_POSITION_INR="${CANARY_MAX_POSITION_INR:-500}"
POLL_INTERVAL="${POLL_INTERVAL:-60}"

COMMAND=(
  env
  "LIVE=true"
  "CANARY=true"
  "WATCHLIST=${CANARY_SYMBOL}"
  "MAX_POSITION_INR=${CANARY_MAX_POSITION_INR}"
  uv run python -m src.execution.orchestrator --broker live --poll-interval "${POLL_INTERVAL}"
)

if [[ "${CANARY_DRY_RUN:-0}" == "1" ]]; then
  printf '%s\n' "${COMMAND[*]} $*"
  exit 0
fi

env \
  LIVE=true \
  CANARY=true \
  WATCHLIST="${CANARY_SYMBOL}" \
  MAX_POSITION_INR="${CANARY_MAX_POSITION_INR}" \
  uv run python -m src.execution.orchestrator --broker live --poll-interval "${POLL_INTERVAL}" "$@"
