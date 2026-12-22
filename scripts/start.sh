#!/usr/bin/env bash
# Builds and starts the app in Docker, then waits until it is healthy.
#
#   scripts/start.sh                 web, API, worker, PostgreSQL and Redis
#   scripts/start.sh --metrics       also Prometheus and Grafana
#   scripts/start.sh --worldmonitor  also WorldMonitor, as its own separate stack

source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

metrics=false
worldmonitor=false
for option in "$@"; do
  case "$option" in
    --metrics) metrics=true ;;
    --worldmonitor) worldmonitor=true ;;
    -h | --help) usage; exit 0 ;;
    *) die "Unknown option $option. See --help." ;;
  esac
done

need_docker
scripts/setup.sh --env-only

setting() { # setting NAME DEFAULT: the shell wins over .env, as it does for Compose
  local value=${!1:-}
  [ -n "$value" ] || value="$(env_get "$ENV_FILE" "$1")"
  printf '%s' "${value:-$2}"
}
address="$(setting BIND_ADDRESS 127.0.0.1)"
if [ "$address" != 127.0.0.1 ] && [ -z "$(setting HARNESS_API_TOKEN "")" ]; then
  die "BIND_ADDRESS=$address lets other computers in, so set HARNESS_API_TOKEN in .env first."
fi

ensure_network
if $worldmonitor; then scripts/worldmonitor.sh start; fi

set -- compose
if $metrics; then set -- "$@" --profile metrics; fi
docker "$@" up --detach --build --wait --wait-timeout 300 ||
  die "Something did not become healthy. Look at: docker compose ps, then docker compose logs"

say "App:     http://localhost:$(setting WEB_PORT 3100)"
say "API:     http://localhost:$(setting API_PORT 8000)/docs"
if $metrics; then
  say "Grafana: http://localhost:$(setting GRAFANA_PORT 3001) (user admin, password in .env)"
fi
