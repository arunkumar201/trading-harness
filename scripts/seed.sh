#!/usr/bin/env bash
# Fills the running app with sample data: a backtest and a few paper orders on made-up prices.
# Then turns the recorded sample day into bar files in data/sample-day, for work on market data.
# Safe to run again, and it refuses to touch an app that uses real prices.
#
#   scripts/seed.sh

source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

case "${1:-}" in
  "") ;;
  -h | --help) usage; exit 0 ;;
  *) die "Unknown option $1. See --help." ;;
esac

need python3 "Install Python 3, or run: uv python install --default"
API_URL="http://localhost:$(setting API_PORT 8000)"
HARNESS_API_TOKEN="$(setting HARNESS_API_TOKEN "")"
HARNESS_PASSWORD="$(setting HARNESS_PASSWORD "")"
export API_URL HARNESS_API_TOKEN HARNESS_PASSWORD
python3 scripts/lib/seed.py

# Nothing in the app reads these bars yet. Delete the folder to load the day again.
bars=data/sample-day
if [ -d "$bars" ]; then
  say "The recorded day is already in $bars"
elif command -v uv >/dev/null 2>&1; then
  rm -rf "$bars.partial"
  uv run --locked --package harness-market python -m harness_market \
    --replay packages/harness/src/harness/sample/recorded_day/ticks.jsonl --out "$bars.partial" >/dev/null
  mv "$bars.partial" "$bars" # only a finished load gets the name
  say "Loaded the recorded day into $bars"
else
  say "Skipped the recorded day, which needs uv. Run scripts/setup.sh first."
fi
