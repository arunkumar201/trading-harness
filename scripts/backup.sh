#!/usr/bin/env bash
# Takes an encrypted base backup of the database and the app's files. The app must be running.
# Run it daily. Between runs PostgreSQL archives its changes by itself, within a minute.
# The first run makes the key. docs/runbooks/restore.md says what to do with it.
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
sql() { db psql -U harness -d harness -Atc "$1" </dev/null; }
db sh -c 'command -v archive-wal' </dev/null >/dev/null 2>&1 ||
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
printf '%s\n' "$recipient" | db sh -c 'cat >/backup/recipient.pub'

cluster="$(sql 'select system_identifier from pg_control_system()')"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
dest="/backup/$cluster/base/$stamp"
# Built under another name, so that a backup that stopped half way is never picked for a restore.
part="/backup/$cluster/part-$stamp"
db mkdir -p "/backup/$cluster/base" "$part" </dev/null

say "Backing up the database"
start_wal="$(sql 'select pg_walfile_name(pg_current_wal_lsn())')"
db sh -c "set -o pipefail
  pg_basebackup -U harness -D - -Ft -X fetch -c fast |
    gzip | age -R /backup/recipient.pub -o $part/base.tar.gz.age" </dev/null
end_epoch="$(sql 'select ceil(extract(epoch from now()))::bigint')"
printf 'start_wal=%s\nend_epoch=%s\n' "$start_wal" "$end_epoch" | db sh -c "cat >$part/info"

files="$(setting MARKET_VOLUME "${project}_market-data")"
if docker volume inspect "$files" >/dev/null 2>&1; then
  say "Backing up the files"
  docker run --rm -v "$files:/files:ro" -v "$backup_dir:/backup" --entrypoint sh "$postgres_image" -c "
    set -eu -o pipefail
    tar -C /files -cf - . | gzip | age -R /backup/recipient.pub -o $part/files.tar.gz.age
    chown postgres $part/files.tar.gz.age"
fi
db mv "$part" "$dest" </dev/null
# Docker Desktop writes to its own machine when it does not share a folder, and says nothing.
[ -f "$backup_dir/$cluster/base/$stamp/info" ] ||
  die "Docker did not write to $backup_dir on this computer. Set BACKUP_DIR to a folder that Docker shares."

# A restored database has a history file that says where it branched off. It was made while archiving
# was off, and a later restore from an older base backup needs it.
db sh -c 'cd "$PGDATA" && for f in pg_wal/*.history; do [ ! -f "$f" ] || archive-wal "$f" "${f#pg_wal/}"; done' </dev/null

# Archive what has happened so far, which also shows that archiving works. The message makes sure
# that there is something to archive: a quiet database has nothing to switch away from.
sql "select pg_logical_emit_message(true, 'backup', '')" >/dev/null
wal="$(sql 'select pg_walfile_name(pg_switch_wal())')"
for _ in $(seq 60); do
  if [ "$(sql "select coalesce(last_archived_wal >= '$wal', false) from pg_stat_archiver")" = t ]; then
    # For Platform health in the app. A database from before that table goes without.
    size="$(db du -sb "$dest" </dev/null | cut -f1)"
    sql "insert into backup_runs values ('$stamp', to_timestamp($end_epoch), $size)" >/dev/null 2>&1 ||
      say "The app will not show this backup under Platform health: start its new version first."
    say "Backup done: $backup_dir/$cluster/base/$stamp"
    exit 0
  fi
  sleep 1
done
die "The base backup is written, but the WAL archive is stuck. Look at: docker compose logs postgres"
