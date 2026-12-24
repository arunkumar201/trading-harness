#!/usr/bin/env bash
# Puts a release on this server. A release that fails its checks goes back to the last good one.
# docs/runbooks/release.md says how to use it.
#
#   infra/deploy/deploy.sh release.env                    refused while the market is open
#   infra/deploy/deploy.sh release.env --force "reason"   goes on anyway, and records why
#   infra/deploy/rollback.sh [--force "reason"]           back to the release before this one

here="$(cd "$(dirname "$0")" && pwd)"
given="$PWD"
source "$here/../../scripts/lib/common.sh"

state="${DEPLOY_STATE_DIR:-$here/state}"
release="" force="" rollback=false
while [ $# -gt 0 ]; do
  case "$1" in
    --force) force="${2:-}"; [ -n "$force" ] || die "--force needs a reason."; shift ;;
    --rollback) rollback=true ;;
    -h | --help) usage; exit 0 ;;
    -*) die "Unknown option $1. See --help." ;;
    *) release="$1" ;;
  esac
  shift
done
case "$state" in /*) ;; *) state="$given/$state" ;; esac
if $rollback; then
  release="$state/previous.env"
  [ -f "$release" ] || die "There is no earlier release to go back to."
fi
[ -n "$release" ] || die "Name the release file. See --help."
case "$release" in /*) ;; *) release="$given/$release" ;; esac
[ -f "$release" ] || die "There is no file $release."

need_docker
need curl "Install curl."
[ -f "$ENV_FILE" ] || die "There is no .env. Run scripts/setup.sh --env-only first."

export COMPOSE_FILE="compose.yaml:infra/deploy/compose.release.yaml"

# Sets API_IMAGE, WEB_IMAGE and CODE_VERSION from a release file.
use() {
  local name ref
  for name in API_IMAGE WEB_IMAGE; do
    ref="$(env_get "$1" "$name")"
    [[ "$ref" =~ ^[a-z0-9./:_-]+@sha256:[0-9a-f]{64}$ ]] || die "$name in $1 must name an image by digest."
    export "$name=$ref"
  done
  CODE_VERSION="$(env_get "$1" COMMIT)"
  export CODE_VERSION
}

# Only images that release.yml signed on main may run. A registry on this computer is for testing.
verify() {
  case "$1" in localhost:* | 127.0.0.1:*) return 0 ;; esac
  need cosign "It checks the signature: https://docs.sigstore.dev/cosign/system_config/installation/"
  cosign verify "$1" \
    --certificate-oidc-issuer https://token.actions.githubusercontent.com \
    --certificate-identity https://github.com/arunkumar201/trading-harness/.github/workflows/release.yml@refs/heads/main \
    >/dev/null || die "$1 is not signed by the release workflow."
}

mkdir -p "$state"
[ -f "$state/.gitignore" ] || echo '*' >"$state/.gitignore"
mkdir "$state/lock" 2>/dev/null || die "Another deploy is running. If not, remove $state/lock."
trap 'rmdir "$state/lock"' EXIT

record() { printf '%s %s %s %s\n' "$(date -u +%FT%TZ)" "$1" "${CODE_VERSION:-unknown}" "${force:+forced: $force}" >>"$state/releases.log"; }

# Fills in what a newer version added, such as MIGRATION_DB_PASSWORD, and changes no value that is set.
scripts/setup.sh --env-only

use "$release"
for ref in "$API_IMAGE" "$WEB_IMAGE"; do
  docker pull --quiet "$ref" >/dev/null || die "Can't pull $ref. Nothing was changed."
  verify "$ref"
done

if [ -z "$force" ]; then
  open="$(docker run --rm --network none "$API_IMAGE" python -c \
    'from harness.calendar import SessionCalendar as C; print("open" if C().is_market_open() else "closed")')" ||
    die "Can't tell whether the market is open. Nothing was changed. To go on: --force \"reason\""
  [ "$open" = closed ] || die "The NSE market is open. Nothing was changed. To go on: --force \"reason\""
fi

# A worker that runs now must move to the new image with the rest.
if [ -n "$(docker compose --profile worker ps --quiet worker 2>/dev/null || true)" ]; then
  profiles="$(setting COMPOSE_PROFILES "")"
  export COMPOSE_PROFILES="${profiles:+$profiles,}worker"
fi

ensure_network
# PostgreSQL has no released image: it is built here, from infra/backup, to hold the backup tools.
docker compose build postgres backup || die "Can't build the PostgreSQL image. Nothing was changed."
docker compose up --detach --no-build --wait postgres redis || die "PostgreSQL or Redis did not start."
# An older database lacks the login of the migrations. The release that runs keeps its rights.
docker compose exec -T postgres sh <infra/postgres/roles.sh >/dev/null ||
  die "Could not make the database roles. Look at: docker compose logs postgres"

# 1. Migrate, while the old release still runs. Migrations must be backward compatible.
if ! $rollback; then
  docker compose run --rm --no-deps migrate python -m harness_api.migrations ||
    die "The migration failed, so the running release was left as it is."
fi

# 2. Halt paper trading. Only a logged-in person can start it again, so this script never does.
halt() {
  # The token goes in through stdin, so it never shows in the process list.
  printf 'header = "Authorization: Bearer %s"\n' "$(setting HARNESS_API_TOKEN "")" |
    curl --silent --fail --max-time 30 --config - --output /dev/null \
      --header 'Content-Type: application/json' --data '{"engaged":true,"reason":"Stopped for a release."}' \
      "http://localhost:$(setting API_PORT 8000)/api/v1/paper/kill-switch"
}
if [ -n "$(docker compose ps --quiet --status running api)" ] && ! halt; then
  [ -n "$force" ] || die "Could not halt trading. Nothing was changed. To go on: --force \"reason\""
  say "Could not halt trading. Going on because of --force."
fi

# Whether an image reads accounts whose finished orders have rows of their own.
reads_rows() {
  docker run --rm --network none "$1" python -c \
    'import sys; from importlib.util import find_spec as f; sys.exit(f("harness_api.core.document") is None)' \
    >/dev/null 2>&1
}

# A release from before those rows refuses such an account, so it would never get ready. The image
# of a release that knows them saves each account in one piece again. Nothing may write meanwhile.
prepare_accounts() {
  local image name
  ! reads_rows "$API_IMAGE" || return 0
  for image in "$@" "$(env_get "$state/current.env" API_IMAGE)" "$(env_get "$state/previous.env" API_IMAGE)"; do
    if [ -z "$image" ] || ! reads_rows "$image"; then continue; fi
    say "Saving the paper accounts the way the older release reads them"
    # One by one: a release may lack one of them.
    for name in api core worker; do
      docker compose --profile '*' stop "$name" || return 1
    done
    API_IMAGE="$image" docker compose run --rm --no-deps -T core python -m harness_api.core.document --join
    return
  done
}

# 3. Change the containers, then check that the app works and runs exactly these images.
start_and_check() {
  docker compose up --detach --no-build --wait --wait-timeout "${DEPLOY_WAIT_SECONDS:-300}" || return 1
  scripts/check.sh || return 1
  # check.sh accepts a degraded app. A release must not leave the books unchecked.
  local ready service id ref
  ready="$(curl --silent --max-time 20 "http://localhost:$(setting API_PORT 8000)/readyz")" || return 1
  grep -q '"status": *"ok"' <<<"$ready" || { echo "FAIL  /readyz is not ok: $ready" >&2; return 1; }
  for service in api web market core worker notifier; do
    ref="$API_IMAGE"
    [ "$service" != web ] || ref="$WEB_IMAGE"
    for id in $(docker compose --profile '*' ps --quiet "$service"); do
      [ "$(docker inspect --format '{{.Config.Image}}' "$id")" = "$ref" ] ||
        { echo "FAIL  $service does not run $ref" >&2; return 1; }
    done
  done
  # Again: with no API running before, as on a first release, step 2 had nothing to halt.
  halt || { echo "FAIL  could not halt trading" >&2; return 1; }
}

# 4. Go on, or go back.
if prepare_accounts && start_and_check; then
  if ! cmp -s "$release" "$state/current.env"; then
    cp "$release" "$state/next.env"
    [ ! -f "$state/current.env" ] || mv "$state/current.env" "$state/previous.env"
    mv "$state/next.env" "$state/current.env"
  fi
  if $rollback; then record rolled-back; else record released; fi
  say "Release ${CODE_VERSION:-unknown} is running. Paper trading is halted: check the account, then resume it in the app."
  exit 0
fi

record failed
[ -f "$state/current.env" ] || die "The release failed and there is no earlier one to go back to. Check the trading state."
say "The release failed. Going back to the last good one."
failed="$API_IMAGE"
use "$state/current.env"
prepare_accounts "$failed" ||
  say "Some paper accounts could not be saved for the older release. It keeps their trading stopped."
start_and_check || die "Going back failed too. Check the trading state. Look at: docker compose logs"
record restored
die "The release failed. The last good one is running again, with paper trading halted."
