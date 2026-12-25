#!/usr/bin/env bash
# Builds and starts the app in Docker, then waits until it is healthy.
#
#   scripts/start.sh                 web, API, market, core, worker, PostgreSQL and Redis
#   scripts/start.sh --https         also HTTPS, for HTTPS_DOMAIN or for localhost
#   scripts/start.sh --metrics       also Prometheus, Alertmanager, Grafana and Jaeger
#   scripts/start.sh --worldmonitor  also WorldMonitor, as its own separate stack
#
# To always start the first two: COMPOSE_PROFILES=https,metrics in .env.

source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

profiles="$(setting COMPOSE_PROFILES "")"
worldmonitor=false
for option in "$@"; do
  case "$option" in
    --https | --metrics) profiles="${profiles:+$profiles,}${option#--}" ;;
    --worldmonitor) worldmonitor=true ;;
    -h | --help) usage; exit 0 ;;
    *) die "Unknown option $option. See --help." ;;
  esac
done

need_docker
scripts/setup.sh --env-only

has() { case ",$profiles," in *",$1,"*) true ;; *) false ;; esac; }
is_local() { case "$1" in 127.* | localhost | ::1) true ;; *) false ;; esac; }
address="$(setting BIND_ADDRESS 127.0.0.1)"
https_address="$(setting HTTPS_BIND_ADDRESS 127.0.0.1)"
domain="$(setting HTTPS_DOMAIN localhost)"
if has https; then
  # Compose would make an empty folder in its place, and the certificate would be missing in it.
  if [ "$(setting HTTPS_CERTIFICATE auto)" = files ]; then
    folder="$(setting HTTPS_CERTIFICATE_DIR "")"
    { [ -f "$folder/fullchain.pem" ] && [ -f "$folder/privkey.pem" ]; } ||
      die "HTTPS_CERTIFICATE=files needs fullchain.pem and privkey.pem in HTTPS_CERTIFICATE_DIR."
  fi
  is_local "$domain" || ! is_local "$https_address" ||
    say "Note: HTTPS_BIND_ADDRESS is $https_address, so only this computer can open https://$domain."
fi
if ! { is_local "$address" && is_local "$https_address"; } &&
  { [ -z "$(setting HARNESS_PASSWORD "")" ] || [ -z "$(setting HARNESS_API_TOKEN "")" ]; }; then
  die "BIND_ADDRESS or HTTPS_BIND_ADDRESS lets other computers in, so set HARNESS_PASSWORD and HARNESS_API_TOKEN in .env first."
fi

ensure_network
if $worldmonitor; then scripts/worldmonitor.sh start; fi

# shellcheck disable=SC2119 # the app's own project needs no options
start_database
export COMPOSE_PROFILES="$profiles"
if has metrics; then
  export JAEGER_URL=http://jaeger:4318 # compose.yaml passes it on to our processes
fi
docker compose up --detach --build --wait --wait-timeout 300 ||
  die "Something did not become healthy. Look at: docker compose ps, then docker compose logs"

say "App:     http://localhost:$(setting WEB_PORT 3100)"
say "API:     http://localhost:$(setting API_PORT 8000)/docs"
note_made_up
if has https; then
  port="$(setting HTTPS_PORT 443)"
  [ "$port" = 443 ] && port="" || port=":$port"
  say "HTTPS:   https://$domain$port"
fi
if ! is_local "$address"; then
  say "Note: other computers can open the app, but can sign in over https only: on a plain http"
  say "      address the browser throws the login cookie away. See \"HTTPS\" in infra/README.md."
fi
if has metrics; then
  say "Grafana: http://localhost:$(setting GRAFANA_PORT 3001) (user admin, password in .env)"
  say "Alerts:  http://localhost:$(setting ALERTMANAGER_PORT 9093)"
  say "Traces:  http://localhost:$(setting JAEGER_PORT 16686)"
fi
