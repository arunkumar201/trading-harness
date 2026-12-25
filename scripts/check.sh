#!/usr/bin/env bash
# Checks that the app started by scripts/start.sh really works, from the outside.
#
#   scripts/check.sh

source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

case "${1:-}" in
  "") ;;
  -h | --help) usage; exit 0 ;;
  *) die "Unknown option $1. See --help." ;;
esac

need_docker
need curl "Install curl."
web="http://localhost:$(setting WEB_PORT 3100)"
api="http://localhost:$(setting API_PORT 8000)"
token="$(setting HARNESS_API_TOKEN "")"
password="$(setting HARNESS_PASSWORD "")"
failed=0

# expect NAME STATUS URL [TEXT]: the address answers with STATUS and, if given, contains TEXT
expect() {
  local body status
  body="$(mktemp)"
  # The token goes in through stdin, so it never shows in the process list.
  status="$(printf 'header = "Authorization: Bearer %s"\n' "$token" |
    curl --silent --max-time 20 --config - --output "$body" --write-out '%{http_code}' "$3" || true)"
  if [ "$status" = "$2" ] && grep -q -- "${4:-}" "$body"; then
    printf 'ok    %s\n' "$1"
  else
    printf 'FAIL  %s (%s answered %s)\n' "$1" "$3" "$status"
    failed=1
  fi
  rm -f "$body"
}

# With a token or a password set, the calls below would still pass while the browser is locked out,
# so sign in the way the browser does: a password, then the cookie. No token.
browser_can_sign_in() {
  local jar status json
  jar="$(mktemp)"
  json=${password//\\/\\\\}
  json=${json//\"/\\\"}
  status="$(printf '{"password":"%s"}' "$json" |
    curl --silent --max-time 20 --cookie-jar "$jar" --output /dev/null --write-out '%{http_code}' \
      --header 'Content-Type: application/json' --header "Origin: $web" --data @- "$web/api/v1/session" || true)"
  if [ "$status" = 204 ]; then
    status="$(curl --silent --max-time 20 --cookie "$jar" --output /dev/null --write-out '%{http_code}' \
      "$web/api/v1/paper/account" || true)"
  fi
  if [ "$status" = 200 ]; then
    echo "ok    a browser can sign in"
  else
    printf 'FAIL  a browser cannot sign in (answered %s). It needs HARNESS_PASSWORD in .env and a login in the API.\n' "$status"
    failed=1
  fi
  rm -f "$jar"
}
if [ -n "$token$password" ]; then browser_can_sign_in; fi

expect "the web app loads" 200 "$web/" '<div id="root"'
expect "a page address opens directly" 200 "$web/portfolio" '<div id="root"'
expect "the database and Redis are connected" 200 "$web/readyz" '"redis": *"ok"'
# Not the overview: that needs stored prices, and a fresh install has none.
expect "market data comes through the web address" 200 "$web/api/v1/market/instruments" '"synthetic"'
expect "the paper account works" 200 "$web/api/v1/paper/account"
expect "live trading is off" 200 "$web/api/v1/services" '"live_trading": *false'
expect "metrics are hidden from the web address" 404 "$web/metrics"
expect "the API has metrics" 200 "$api/metrics" http_request_duration_seconds

if [ -n "$(docker compose --profile https ps --quiet https)" ]; then
  domain="$(setting HTTPS_DOMAIN localhost)"
  port="$(setting HTTPS_PORT 443)"
  # From here, whatever address the name has. Only a certificate for localhost or "internal" is unknown to curl.
  trust=(--resolve "$domain:$port:127.0.0.1")
  case "$domain $(setting HTTPS_CERTIFICATE auto)" in localhost* | *internal) trust+=(--insecure) ;; esac
  if curl --silent --fail --max-time 20 "${trust[@]}" "https://$domain:$port/readyz" --output /dev/null; then
    echo "ok    the app answers over https"
  else
    echo "FAIL  https://$domain:$port does not work. Look at: docker compose logs https"
    failed=1
  fi
fi

# "migrate" ends by itself once the database is up to date.
stopped="$(docker compose --profile '*' ps --all --format '{{.Service}} {{.State}} {{.ExitCode}} {{.Health}}' |
  awk '$1 == "migrate" && $2 == "exited" && $3 == 0 { next }
    $2 != "running" || ($4 != "" && $4 != "healthy")')"
if [ -z "$stopped" ]; then
  echo "ok    every container is running"
else
  printf 'FAIL  containers with a problem:\n%s\n' "$stopped"
  failed=1
fi

if [ -n "$(docker compose --profile metrics ps --quiet prometheus)" ]; then
  # A target can take one 15-second round to show up.
  for _ in 1 2 3 4 5 6 7 8; do
    down="$(docker compose --profile metrics exec -T prometheus \
      promtool query instant http://localhost:9090 'up == 0' || echo unreachable)"
    [ -n "$down" ] || break
    sleep 5
  done
  if [ -z "$down" ]; then
    echo "ok    Prometheus reads every service"
  else
    printf 'FAIL  Prometheus cannot read:\n%s\n' "$down"
    failed=1
  fi
fi

[ "$failed" = 0 ] || die "The app is not fully working. Look at: docker compose logs"
say "Everything works"
