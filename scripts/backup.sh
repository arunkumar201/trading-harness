#!/usr/bin/env bash
# Takes an encrypted base backup of the database and the app's files now. The app must be running.
# The first run makes the key, and from then on the `backup` container takes one each day by itself.
# Between runs PostgreSQL archives its changes, within a minute. docs/runbooks/restore.md says more.
#
#   scripts/backup.sh

source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"
source "$ROOT/scripts/lib/backup.sh"

case "${1:-}" in
  "") ;;
  -h | --help) usage; exit 0 ;;
  *) die "Unknown option $1. See --help." ;;
esac

need_docker
db() { docker compose exec -T -u postgres postgres "$@"; }
db sh -c 'command -v take-backup' </dev/null >/dev/null 2>&1 ||
  die "PostgreSQL is not running with backup support. Run scripts/start.sh first."
# Docker makes the folder as root on Linux.
docker compose exec -T -u root postgres chown postgres /backup </dev/null

if [ ! -f "$key_file" ]; then
  [ ! -f "$backup_dir/recipient.pub" ] ||
    die "The backups here need a key that is not at $key_file. Put it back, or set BACKUP_KEY_FILE."
  (umask 077 && mkdir -p "$(dirname "$key_file")" && db age-keygen </dev/null 2>/dev/null >"$key_file.new")
  mv "$key_file.new" "$key_file"
  say "Made a new key: $key_file. Copy it off this computer: without it no backup can be read."
fi
recipient="$(db age-keygen -y <"$key_file")"
[ ! -f "$backup_dir/recipient.pub" ] || [ "$(cat "$backup_dir/recipient.pub")" = "$recipient" ] ||
  die "$key_file is not the key of the backups in $backup_dir."
[ -f "$backup_dir/recipient.pub" ] || printf '%s\n' "$recipient" | db sh -c 'cat >/backup/recipient.pub'
# Docker Desktop writes to its own machine when it does not share a folder, and says nothing.
[ -f "$backup_dir/recipient.pub" ] ||
  die "Docker did not write to $backup_dir on this computer. Set BACKUP_DIR to a folder that Docker shares."

# infra/backup/take.sh. The one that runs by the clock does the same.
docker compose run --rm --no-deps -T backup take-backup </dev/null
if [ -n "$(setting BACKUP_COPY_TO "")" ]; then
  say "Copying the backups to the other place"
  docker compose run --rm --no-deps -T backup copy-backups </dev/null
fi
say "The backups are in $backup_dir"
