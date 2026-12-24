#!/usr/bin/env bash
# Stops the app. Your data stays.
#
#   scripts/stop.sh              stop the app, and WorldMonitor if it runs
#   scripts/stop.sh --delete-data  also delete the app's database, after you confirm

source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

delete=false
case "${1:-}" in
  "") ;;
  --delete-data) delete=true ;;
  -h | --help) usage; exit 0 ;;
  *) die "Unknown option $1. See --help." ;;
esac

need_docker
[ -f "$ENV_FILE" ] || die "There is no .env, so nothing was started from this folder."
if $delete; then
  printf 'This deletes all orders, chats, forecasts and metrics for good. Type "delete" to go on: '
  read -r answer
  [ "$answer" = delete ] || die "Nothing was deleted."
fi

scripts/worldmonitor.sh stop
if $delete; then
  docker compose --profile '*' down --volumes
  # Redis wrote this one before Valkey took its place, so compose.yaml no longer names it.
  old="$(setting COMPOSE_PROJECT_NAME trading-harness)_redis-data"
  if docker volume inspect "$old" >/dev/null 2>&1; then docker volume rm "$old" >/dev/null; fi
else
  docker compose --profile '*' down
fi
