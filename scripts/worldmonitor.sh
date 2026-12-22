#!/usr/bin/env bash
# Runs WorldMonitor (AGPL-3.0, github.com/koala73/worldmonitor) next to the app, never inside it.
# It follows WorldMonitor's own self-hosting guide, keeps its own Redis and its own .env, and
# lives in .worldmonitor/, which git ignores. The app talks to it over HTTP only.
#
#   scripts/worldmonitor.sh start    download the pinned version, start it, load its data
#   scripts/worldmonitor.sh stop     stop it and keep its data
#   scripts/worldmonitor.sh status   show its containers

source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

# To move to a newer version, change this commit and the image digests in infra/worldmonitor/compose.yaml.
COMMIT=726cd04f20652e0897104b2a75506b90de6bb090
HOME_DIR="$ROOT/.worldmonitor"
WM_ENV="$HOME_DIR/.env"

wm() {
  docker compose --project-directory "$HOME_DIR" --env-file "$WM_ENV" \
    -f "$HOME_DIR/docker-compose.yml" -f "$ROOT/infra/worldmonitor/compose.yaml" \
    --profile seeders "$@"
}

download() {
  need git "Install git."
  [ "$(git -C "$HOME_DIR" rev-parse --verify -q HEAD 2>/dev/null)" != "$COMMIT" ] || return 0
  say "Downloading WorldMonitor"
  git init -q "$HOME_DIR"
  git -C "$HOME_DIR" fetch -q --depth 1 https://github.com/koala73/worldmonitor "$COMMIT"
  git -C "$HOME_DIR" checkout -q --detach FETCH_HEAD
}

configure() {
  local name
  (umask 077 && touch "$WM_ENV")
  for name in RELAY_SHARED_SECRET REDIS_PASSWORD REDIS_TOKEN WM_SESSION_SECRET WORLDMONITOR_RELAY_KEY; do
    env_fill "$WM_ENV" "$name" "$(random_secret)"
  done
  # The key our API sends. WorldMonitor accepts it, and our .env holds the same one.
  env_fill "$WM_ENV" WORLDMONITOR_VALID_KEYS "wm_$(openssl rand -hex 20)"
  scripts/setup.sh --env-only
  env_fill "$ENV_FILE" WORLDMONITOR_API_KEY "$(env_get "$WM_ENV" WORLDMONITOR_VALID_KEYS)"
  env_fill "$ENV_FILE" WORLDMONITOR_URL "http://worldmonitor:8080"
  # Data keys are set once, in our .env, and handed on.
  local value
  for name in FINNHUB_API_KEY FRED_API_KEY EIA_API_KEY LLM_API_URL LLM_API_KEY LLM_MODEL; do
    value="$(env_get "$ENV_FILE" "$name")"
    if [ -n "$value" ]; then env_fill "$WM_ENV" "$name" "$value"; fi
  done
}

case "${1:-}" in
  start)
    need_docker
    need openssl "It creates WorldMonitor's passwords."
    download
    configure
    ensure_network
    wm up --detach
    say "WorldMonitor: http://localhost:3000 (its first data load takes several minutes)"
    ;;
  stop)
    [ -f "$WM_ENV" ] || exit 0
    need_docker
    wm down
    ;;
  status)
    [ -f "$WM_ENV" ] || { say "WorldMonitor is not set up."; exit 0; }
    need_docker
    wm ps
    ;;
  -h | --help) usage ;;
  *) usage; exit 1 ;;
esac
