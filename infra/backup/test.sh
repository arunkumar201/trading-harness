#!/usr/bin/env bash
# The restore test: backs up sample data and restores it, in containers of its own that it removes.
# Needs Docker. CI runs it weekly. It never touches your app's containers, volumes or backups.
#
#   infra/backup/test.sh

source "$(dirname "${BASH_SOURCE[0]}")/../../scripts/lib/common.sh"

need_docker

# Its own project, folders, key and passwords. The shell wins over .env.
export COMPOSE_PROJECT_NAME="i100-test-$$"
# In the clone, not in /tmp: Docker does not share every folder of a Mac with its containers.
tmp="$(mktemp -d "$ROOT/.restore-test.XXXXXX")"
export BACKUP_DIR="$tmp/backups" BACKUP_KEY_FILE="$tmp/backup.key"
export POSTGRES_VOLUME="" MARKET_VOLUME="" IMAGE_TAG="${IMAGE_TAG:-local}"
for name in POSTGRES_PASSWORD APP_DB_PASSWORD MIGRATION_DB_PASSWORD MONITOR_DB_PASSWORD REDIS_PASSWORD GRAFANA_ADMIN_PASSWORD \
  HARNESS_API_TOKEN; do
  export "$name=$(random_secret)"
done
api="trading-harness/api:$IMAGE_TAG"
postgres="trading-harness/postgres:$IMAGE_TAG"
target="$COMPOSE_PROJECT_NAME-restored"

cleanup() {
  docker compose down >/dev/null 2>&1 || true
  local name
  for name in "$COMPOSE_PROJECT_NAME-restored" "$COMPOSE_PROJECT_NAME-again"; do
    docker rm -f "$name" >/dev/null 2>&1 || true
    docker volume rm "$name" "$name-files" >/dev/null 2>&1 || true
  done
  docker volume rm "${COMPOSE_PROJECT_NAME}_postgres-data" "${COMPOSE_PROJECT_NAME}_postgres-socket" "${COMPOSE_PROJECT_NAME}_market-data" >/dev/null 2>&1 || true
  # On Linux the backup files belong to the container's users, so a container removes them.
  docker run --rm -v "$tmp:/t" --entrypoint rm "$postgres" -rf /t/backups >/dev/null 2>&1 || true
  rm -rf "$tmp"
}
trap cleanup EXIT

fail() { die "TEST FAILED: $*"; }
sql() { docker compose exec -T postgres psql -U harness -d harness -Atc "$1"; }
# order N: a paper order for the Nth stock, through the real API code, so the ledger and audit log are real too.
order() {
  docker run --rm --network "container:$(docker compose ps -q postgres)" \
    -e "DATABASE_URL=postgresql://harness_app@127.0.0.1:5432/harness" -e HARNESS_API_TOKEN -e RESEARCH_IN_API=false \
    -v "$ROOT/infra/backup/sample_order.py:/sample_order.py:ro" "$api" python /sample_order.py "$1" >/dev/null
}
migrate() {
  docker run --rm --network "container:$(docker compose ps -q postgres)" \
    -e "DATABASE_URL=postgresql://harness_migrate@127.0.0.1:5432/harness" "$api" python -m harness_api.migrations >/dev/null
}
# Ends the current WAL segment and waits until it is in the archive.
archive() {
  local wal
  wal="$(sql 'select pg_walfile_name(pg_switch_wal())')"
  for _ in $(seq 60); do
    [ "$(sql "select coalesce(last_archived_wal >= '$wal', false) from pg_stat_archiver")" = t ] && return
    sleep 1
  done
  fail "WAL was not archived"
}
restore() { printf '%s\n' "$target" | scripts/restore.sh --into "$target" "$@"; }
forget() { docker volume rm "$target" "$target-files" >/dev/null; }
# refused WHAT TEXT [OPTIONS...]: restore must fail, say TEXT and leave nothing behind.
refused() {
  local what=$1 text=$2 out
  shift 2
  out="$(restore "$@" 2>&1)" && fail "$what was restored"
  grep -q "$text" <<<"$out" || fail "$what: expected '$text' in: $out"
  ! docker volume inspect "$target" >/dev/null 2>&1 || fail "$what left a volume behind"
}
damage() { docker run --rm -v "$tmp:/t" --entrypoint sh "$postgres" -c "cp /t/backups/$1 /t/keep &&
  printf XXXXXXXX | dd of=/t/backups/$1 bs=1 seek=300 conv=notrunc 2>/dev/null"; }
repair() { docker run --rm -v "$tmp:/t" --entrypoint cp "$postgres" /t/keep "/t/backups/$1"; }

say "Starting a database with sample data"
docker compose build postgres api
docker compose up --detach --wait postgres
docker volume create "${COMPOSE_PROJECT_NAME}_market-data" \
  --label "com.docker.compose.project=$COMPOSE_PROJECT_NAME" --label com.docker.compose.volume=market-data >/dev/null
docker run --rm -v "${COMPOSE_PROJECT_NAME}_market-data:/files" --entrypoint sh "$postgres" \
  -c 'echo sample-prices >/files/prices.csv'
migrate
order 0

say "Backing up"
scripts/backup.sh
order 1
# The chosen minute: after the second order, before the third.
sleep $((61 - 10#$(date +%S)))
minute="$(date -u '+%Y-%m-%d %H:%M+00:00')"
sleep 2
order 2
archive

say "Restoring to $minute"
out="$(restore --time "$minute")" || fail "restore to a minute: $out"
echo "$out"
grep -q '^rows paper_orders 2$' <<<"$out" || fail "that minute had 2 orders"
grep -q '^audit ok' <<<"$out" || fail "no audit check"
grep -q '^ledger ok' <<<"$out" || fail "no ledger check"
[ "$(docker run --rm -v "$target-files:/f:ro" --entrypoint cat "$postgres" /f/prices.csv)" = sample-prices ] ||
  fail "files were not restored"
refused_existing="$(restore 2>&1)" && fail "restored over an existing database"
grep -q 'already exists' <<<"$refused_existing" || fail "$refused_existing"
forget

say "Restoring everything"
out="$(restore)" || fail "restore: $out"
grep -q '^rows paper_orders 3$' <<<"$out" || fail "the newest state had 3 orders"
forget

out="$(echo wrong | scripts/restore.sh --into "$target" 2>&1)" && fail "restored without the name"
! docker volume inspect "$target" >/dev/null 2>&1 || fail "a wrong name left a volume"

say "Damaged backups are reported, not restored"
cluster="$(sql 'select system_identifier from pg_control_system()')"
base="$cluster/base/$(ls "$BACKUP_DIR/$cluster/base")"
# On Linux only the container's users may open the archive folder, so list it from a container.
wals() { docker run --rm -v "$tmp:/t" --entrypoint sh "$postgres" -c "cd /t/backups/$cluster/wal && ls ./*.gz.age" | cut -c3-; }
wal="$cluster/wal/$(wals | tail -n 1)"
for file in "$base/base.tar.gz.age" "$base/files.tar.gz.age" "$wal"; do
  damage "$file"
  refused "a damaged $file" "DAMAGED: $file"
  repair "$file"
done
refused "a time before the first backup" "No base backup" --time "2000-01-01 00:00+00:00"
mv_wal() { docker run --rm -v "$tmp:/t" --entrypoint mv "$postgres" "/t/$1" "/t/$2"; }
hole="backups/$cluster/wal/$(wals | tail -n 2 | head -n 1)"
mv_wal "$hole" hole
refused "an archive with a hole" "MISSING"
mv_wal hole "$hole"

say "Running on the restored copy, as docs/runbooks/restore.md says, and backing that up"
restore --time "$minute" >/dev/null || fail "restore before the switch"
docker compose down >/dev/null 2>&1
export POSTGRES_VOLUME="$target" MARKET_VOLUME="$target-files"
docker compose up --detach --wait postgres
[ "$(sql 'select count(*) from paper_orders')" = 2 ] || fail "the app did not get the restored copy"
order 3
scripts/backup.sh
target="$COMPOSE_PROJECT_NAME-again"
out="$(restore)" || fail "restore after the switch: $out"
grep -q '^rows paper_orders 3$' <<<"$out" || fail "the order made after the switch was lost"
forget

say "Restore test passed"
