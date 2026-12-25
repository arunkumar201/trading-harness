#!/usr/bin/env bash
# Releases, fails a release and rolls back on this computer, with a throwaway registry and database.
#
#   infra/deploy/test.sh                          builds both images first
#   infra/deploy/test.sh API_IMAGE WEB_IMAGE      tests images that are already built

source "$(dirname "${BASH_SOURCE[0]}")/../../scripts/lib/common.sh"

name="${RELEASE_TEST_NAME:-release-test}"
# The test deletes this project's database when it ends, so it may never name a real one.
[[ "$name" == *release-test* ]] || die "RELEASE_TEST_NAME must contain release-test."
export COMPOSE_PROJECT_NAME="$name" DEPLOY_WAIT_SECONDS=180
export WEB_PORT="${WEB_PORT:-3300}" API_PORT="${API_PORT:-8300}" BIND_ADDRESS=127.0.0.1
registry="localhost:${REGISTRY_PORT:-5300}"
work="$(mktemp -d)"
export DEPLOY_STATE_DIR="$work/state"
started=false

cleanup() {
  if $started; then
    # Only ever the test's own project, with its own volumes.
    API_IMAGE=x WEB_IMAGE=x docker compose -f compose.yaml -f infra/deploy/compose.release.yaml \
      --profile '*' down --volumes >/dev/null 2>&1 || true
    docker rm --force --volumes "$name-registry" >/dev/null 2>&1 || true
  fi
  rm -rf "$work"
}
trap cleanup EXIT
fail() { die "Release test: $*"; }

# An open market refuses the release before anything changes. A stand-in docker answers "open".
say "Refused in market hours"
mkdir "$work/bin"
cat >"$work/bin/docker" <<'STUB'
#!/bin/sh
echo "$*" >>"$STUB_LOG"
[ "$1" != run ] || echo open
STUB
chmod +x "$work/bin/docker"
digest="sha256:$(printf '0%.0s' {1..64})"
printf 'API_IMAGE=localhost:1/a@%s\nWEB_IMAGE=localhost:1/w@%s\n' "$digest" "$digest" >"$work/open.env"
made=false
[ -f .env ] || made=true
scripts/setup.sh --env-only
# A release is tested on sample prices. A .env that was already here stays as it is.
if $made; then
  echo "MARKET_PROVIDER=synthetic" >>.env
  echo "DAILY_PRICES=sample" >>.env
fi
if out="$(PATH="$work/bin:$PATH" STUB_LOG="$work/stub.log" infra/deploy/deploy.sh "$work/open.env" 2>&1)"; then
  fail "deployed while the market was open"
fi
grep -q "market is open" <<<"$out" || fail "wrong refusal: $out"
! grep -qE ' (up|stop|down)( |$)' "$work/stub.log" || fail "containers were touched"

need_docker
started=true
docker run --detach --name "$name-registry" --publish "127.0.0.1:${registry#*:}:5000" \
  registry@sha256:a3d8aaa63ed8681a604f1dea0aa03f100d5895b6a58ace528858a7b332415373 >/dev/null

# publish IMAGE REPO: pushes to the throwaway registry and prints the reference by digest.
publish() {
  docker tag "$1" "$registry/$2"
  docker push --quiet "$registry/$2" >/dev/null
  docker image inspect --format '{{range .RepoDigests}}{{println .}}{{end}}' "$registry/$2" |
    grep "^$registry/${2%:*}@"
}
# derive BASE REPO DOCKERFILE_LINES: a variant of an image, published under its own digest.
derive() {
  printf 'FROM %s\n%b\n' "$1" "$3" | docker build --quiet --tag "$name/variant" - >/dev/null
  publish "$name/variant" "$2"
}
release_file() { printf 'COMMIT=%s\nAPI_IMAGE=%s\nWEB_IMAGE=%s\n' "$1" "$2" "$3" >"$work/$1.env"; }
deploy() { infra/deploy/deploy.sh "$work/$1.env" --force "local release test"; }
running() {
  local id
  id="$(docker ps --quiet --filter "label=com.docker.compose.project=$name" \
    --filter "label=com.docker.compose.service=$1")"
  docker inspect --format '{{.Config.Image}}' "$id"
}
halted() {
  local body
  body="$(printf 'header = "Authorization: Bearer %s"\n' "$(setting HARNESS_API_TOKEN "")" |
    curl --silent --fail --max-time 20 --config - "http://localhost:$API_PORT/api/v1/services")"
  grep -q '"state": *"HALTED"' <<<"$body"
}

if [ $# -eq 2 ]; then
  api="$1" web="$2"
  docker pull --quiet "$api" >/dev/null
  docker pull --quiet "$web" >/dev/null
else
  say "Building the images"
  docker build --quiet --tag "$name/api" --file infra/docker/api.Dockerfile .
  docker build --quiet --tag "$name/web" --file infra/docker/web.Dockerfile .
  api="$(publish "$name/api" "$name/api:good")"
  web="$(publish "$name/web" "$name/web:good")"
fi

say "First release"
release_file first "$api" "$web"
deploy first || fail "the first release failed"
[ "$(running api)" = "$api" ] && [ "$(running web)" = "$web" ] || fail "other digests are running"
halted || fail "paper trading was not halted"

say "A release that fails its smoke test goes back by itself"
# Healthy containers, but no web app in them: only the smoke test can see it.
broken="$(derive "$web" "$name/web:broken" 'USER root\nRUN rm /usr/share/nginx/html/index.html\nUSER 101')"
release_file broken "$api" "$broken"
if deploy broken; then fail "a broken release was accepted"; fi
[ "$(running web)" = "$web" ] || fail "the broken release is still running"
cmp -s "$work/first.env" "$DEPLOY_STATE_DIR/current.env" || fail "the broken release was recorded as good"

say "Second release, then rollback"
second_api="$(derive "$api" "$name/api:second" 'LABEL release=second')"
release_file second "$second_api" "$web"
deploy second || fail "the second release failed"
[ "$(running api)" = "$second_api" ] || fail "the second release is not running"
infra/deploy/rollback.sh --force "local release test" || fail "the rollback failed"
[ "$(running api)" = "$api" ] || fail "the rollback did not restore the first digest"

say "Release test passed"
