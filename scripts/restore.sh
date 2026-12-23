#!/usr/bin/env bash
# Restores a backup into a new, empty database volume, checks it and leaves your running app alone.
# Asks for the name again. docs/runbooks/restore.md says how to switch the app to the result.
#
#   scripts/restore.sh --into NAME                               everything in the backup
#   scripts/restore.sh --into NAME --time "2026-12-22 14:30+05:30"  as it was at that minute

source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"
source "$ROOT/scripts/lib/backup.sh"

into=""
time=""
while [ $# -gt 0 ]; do
  case "$1" in
    --into) into="${2:-}"; shift 2 || die "--into needs a name" ;;
    --time) time="${2:-}"; shift 2 || die "--time needs a time" ;;
    -h | --help) usage; exit 0 ;;
    *) die "Unknown option $1. See --help." ;;
  esac
done
[[ "$into" =~ ^[a-zA-Z0-9][a-zA-Z0-9_.-]+$ ]] ||
  die "Give the new database a name of letters, digits, _ . or -: --into NAME. See --help."

need_docker
[ -f "$key_file" ] || die "The key is not at $key_file. Put it back, or set BACKUP_KEY_FILE."
files="$into-files"
for volume in "$into" "$files"; do
  ! docker volume inspect "$volume" >/dev/null 2>&1 ||
    die "The volume $volume already exists. A restore only goes into a new one."
done
! docker container inspect "$into" >/dev/null 2>&1 || die "The container $into already exists."

api_image="trading-harness/api:$(setting IMAGE_TAG local)"
docker image inspect "$postgres_image" >/dev/null 2>&1 || docker compose build postgres
docker image inspect "$api_image" >/dev/null 2>&1 || docker compose build api

target=""
if [ -n "$time" ]; then
  target="$(docker run --rm "$api_image" python -c '
import math, sys
from datetime import datetime
moment = datetime.fromisoformat(sys.argv[1])
if moment.tzinfo is None:
    sys.exit(1)
print(math.floor(moment.timestamp()))' "$time" 2>/dev/null)" ||
    die "Write --time with its offset from UTC, such as \"2026-12-22 14:30+05:30\"."
fi

# The newest base backup that was finished by then.
base=""
newest=0
for info in "$backup_dir"/*/base/*/info; do
  [ -f "$info" ] || continue
  end="$(env_get "$info" end_epoch)"
  if [ "$end" -gt "$newest" ] && { [ -z "$target" ] || [ "$end" -le "$target" ]; }; then
    newest=$end
    base="$(dirname "$info")"
  fi
done
[ -n "$base" ] || die "No base backup in $backup_dir was finished by ${time:-now}."
stamp="$(basename "$base")"
cluster="$(basename "$(dirname "$(dirname "$base")")")"

say "Restoring the base backup of $stamp${time:+, then changes up to $time}"
printf 'Type the name of the new database again: '
read -r answer || answer=""
[ "$answer" = "$into" ] || die "The names differ. Nothing was restored."

# Only what this run made is removed, and only if it fails.
undo() {
  docker rm -f "$into" >/dev/null 2>&1 || true
  docker volume rm "$into" "$files" >/dev/null 2>&1 || true
}
trap undo EXIT
docker volume create "$into" >/dev/null
mounts=(-v "$into:/var/lib/postgresql" -v "$backup_dir:/backup:ro" -v "$key_file:/key:ro")
if [ -f "$base/files.tar.gz.age" ]; then
  docker volume create "$files" >/dev/null
  mounts+=(-v "$files:/files")
fi
docker run --rm "${mounts[@]}" --entrypoint unpack-backup "$postgres_image" \
  "$cluster" "$stamp" "$(env_get "$base/info" start_wal)" ||
  die "Nothing was restored."

# No network: only this script reaches it. No archiving: a restore must not add to the backups.
options=(-c archive_mode=off -c "restore_command=cp /var/lib/postgresql/restore-wal/%f %p")
if [ -n "$time" ]; then
  options+=(-c "recovery_target_time=$time" -c recovery_target_action=promote)
fi
docker run -d --name "$into" --network none -v "$into:/var/lib/postgresql" "$postgres_image" \
  postgres "${options[@]}" >/dev/null
while true; do
  state="$(docker exec "$into" psql -U harness -d harness -h 127.0.0.1 -Atc 'select pg_is_in_recovery()' 2>/dev/null || true)"
  [ "$state" != f ] || break
  if [ "$(docker inspect -f '{{.State.Running}}' "$into")" != true ]; then
    docker logs --tail 15 "$into" >&2
    die "PostgreSQL could not recover. If it says the target was not reached, the archive holds nothing
newer than $time: leave --time out to restore everything."
  fi
  sleep 1
done
docker exec "$into" rm -rf /var/lib/postgresql/restore-wal
trap - EXIT

say "Checking"
checked=true
docker run --rm --network "container:$into" -v "$ROOT/infra/backup/check.py:/check.py:ro" \
  "$api_image" python /check.py || checked=false
docker stop "$into" >/dev/null
docker rm "$into" >/dev/null
$checked || die "A check failed. The restored volume $into is kept for you to look at. Don't use it as it is."
say "Restored into the volume $into. Your app still uses its own: docs/runbooks/restore.md says how to switch."
