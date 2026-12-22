#!/usr/bin/env bash
# Fills the running app with sample data: a backtest and a few paper orders on made-up prices.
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
export API_URL HARNESS_API_TOKEN
exec python3 scripts/lib/seed.py
