#!/usr/bin/env bash
# Run Momentum Sense locally without AWS: the live-sources console with replay, hybrid and live modes.
#   scripts/run_local.sh            console on :8600 using .env
#   scripts/run_local.sh --demo     offline demo source, no keys, no model calls
set -euo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python
if [ ! -x "$PY" ]; then
  python3.13 -m venv .venv && "$PY" -m pip install -q requests anthropic pytest
fi
# Never write to the deployed table or runtime from a local run.
unset MS_TABLE MS_BUCKET AGENT_RUNTIME_ARN
if [ "${1:-}" = "--demo" ]; then
  shift
  export LIVE_ENABLED=true SENSING_MODE=hybrid LIVE_USE_MODEL=false
  export LIVE_FIXTURE_FILE=data/live_demo/demo_items.json
  export LIVE_STATE_DIR="${LIVE_STATE_DIR:-data/state/live_demo}"
fi
exec "$PY" src/live_server.py serve --port "${LIVE_CONSOLE_PORT:-8600}" "$@"
