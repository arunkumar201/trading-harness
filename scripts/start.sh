#!/usr/bin/env bash
# Builds and starts the app in Docker, then waits until it is healthy.
#
#   scripts/start.sh                 web, API, market, core, worker, PostgreSQL and Redis
#   scripts/start.sh --metrics       also Prometheus, Grafana and Jaeger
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

address="$(setting BIND_ADDRESS 127.0.0.1)"
if [ "$address" != 127.0.0.1 ] &&
  { [ -z "$(setting HARNESS_PASSWORD "")" ] || [ -z "$(setting HARNESS_API_TOKEN "")" ]; }; then
  die "BIND_ADDRESS=$address lets other computers in, so set HARNESS_PASSWORD and HARNESS_API_TOKEN in .env first."
fi

ensure_network
if $worldmonitor; then scripts/worldmonitor.sh start; fi

# shellcheck disable=SC2119 # the app's own project needs no options
start_database
set -- compose
if $metrics; then
  set -- "$@" --profile metrics
  export JAEGER_URL=http://jaeger:4318 # compose.yaml passes it on to our processes
fi
docker "$@" up --detach --build --wait --wait-timeout 300 ||
  die "Something did not become healthy. Look at: docker compose ps, then docker compose logs"

say "App:     http://localhost:$(setting WEB_PORT 3100)"
say "API:     http://localhost:$(setting API_PORT 8000)/docs"
case "$address" in
  127.* | localhost | ::1) ;;
  *)
    say "Note: other computers can open the app, but can sign in over https only: on a plain http"
    say "      address the browser throws the login cookie away. Put a proxy with HTTPS in front. See infra/README.md."
    ;;
esac
if $metrics; then
  say "Grafana: http://localhost:$(setting GRAFANA_PORT 3001) (user admin, password in .env)"
  say "Traces:  http://localhost:$(setting JAEGER_PORT 16686)"
fi
