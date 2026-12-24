#!/bin/sh
# take-backup: one encrypted base backup of the database and the app's files, then removes old ones.
# Runs in the `backup` container, by the clock (schedule.sh) or from scripts/backup.sh.
# It reaches PostgreSQL through its socket, /files is the market-data volume and $PGDATA is read-only.
set -eu -o pipefail

root="${BACKUP_ROOT:-/backup}"
files="${FILES_ROOT:-/files}"
keep_days="${BACKUP_KEEP_DAYS:-30}"

say() { echo "==> $*"; }
die() { echo "Error: $*" >&2; exit 1; }
sql() { psql -X -U harness -d harness -Atc "$1"; }

case "$keep_days" in *[!0-9]*) die "BACKUP_KEEP_DAYS must be a whole number, not: $keep_days" ;; esac
[ -f "$root/recipient.pub" ] || die "There is no backup key yet. Run scripts/backup.sh once."
exec 9>"$root/.lock"
flock -n 9 || die "Another backup is running."
cluster="$(sql 'select system_identifier from pg_control_system()')" ||
  die "PostgreSQL does not answer on its socket. Run scripts/start.sh first."
# Folders are made and removed under this name, so it must be what PostgreSQL always gives.
case "$cluster" in '' | *[!0-9]*) die "PostgreSQL gave no usable name for itself." ;; esac
here="${root:?}/${cluster:?}"

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
dest="$here/base/$stamp"
# Built under another name, so that a backup that stopped half way is never picked for a restore.
part="$here/part-$stamp"
mkdir -p "$here/base" "$here/wal" "$part"
# PostgreSQL writes to the same folders, as its own user.
chown postgres "$here" "$here/base" "$here/wal" "$part"
# Nothing is kept of a backup that failed.
trap 'rm -rf "${root:?}/${cluster:?}/part-${stamp:?}"' EXIT

say "Backing up the database"
start_wal="$(sql 'select pg_walfile_name(pg_current_wal_lsn())')"
pg_basebackup -U harness -D - -Ft -X fetch -c fast | gzip | age -R "$root/recipient.pub" -o "$part/base.tar.gz.age"
end_epoch="$(sql 'select ceil(extract(epoch from now()))::bigint')"
if [ -d "$files" ]; then
  say "Backing up the files"
  tar -C "$files" -cf - . | gzip | age -R "$root/recipient.pub" -o "$part/files.tar.gz.age"
fi
printf 'start_wal=%s\nend_epoch=%s\n' "$start_wal" "$end_epoch" >"$part/info"
chown -R postgres "$part"
mv "$part" "$dest"

# A restored database has a history file that says where it branched off. It was made while archiving
# was off, and a later restore from an older base backup needs it.
cd "$PGDATA"
for file in pg_wal/*.history; do
  [ ! -f "$file" ] || archive-wal "$file" "${file#pg_wal/}"
done
chown -R postgres "$here/wal"

# Archive what has happened so far, which also shows that archiving works. The message makes sure
# that there is something to archive: a quiet database has nothing to switch away from.
sql "select pg_logical_emit_message(true, 'backup', '')" >/dev/null
wal="$(sql 'select pg_walfile_name(pg_switch_wal())')"
tries=0
until [ "$(sql "select coalesce(last_archived_wal >= '$wal', false) from pg_stat_archiver")" = t ]; do
  tries=$((tries + 1))
  [ "$tries" -lt 60 ] ||
    die "The base backup is written, but the WAL archive is stuck. Look at: docker compose logs postgres"
  sleep 1
done
# For Platform health in the app. A database from before that table goes without.
size="$(($(du -sk "$dest" | cut -f1) * 1024))"
sql "insert into backup_runs values ('$stamp', to_timestamp($end_epoch), $size)" >/dev/null 2>&1 ||
  say "The app will not show this backup under Platform health: start its new version first."
say "Backup done: $cluster/base/$stamp"

# Old backups go only now, after a good one, and the newest two always stay. Only of this database:
# the folder of another one is left alone.
[ "$keep_days" -gt 0 ] || exit 0
oldest_kept="$(date -u -d "@$(($(date +%s) - keep_days * 86400))" +%Y%m%dT%H%M%SZ)"
stamps="$(find "$here/base" -mindepth 1 -maxdepth 1 -type d -name '2*Z' | sed 's|.*/||' | sort)"
total="$(echo "$stamps" | wc -l)"
for name in $stamps; do # oldest first
  [ "$total" -gt 2 ] || break
  expr "x$name" \< "x$oldest_kept" >/dev/null || break
  rm -rf "${root:?}/${cluster:?}/base/${name:?}"
  total=$((total - 1))
  say "Removed the old backup $name"
done

# Changes from before the oldest backup that is left can't be used any more. The first 8 characters are the
# timeline. History files are small, and an older one may still be needed: they stay.
first="$(echo "$stamps" | tail -n "$total" | head -n 1)"
first_wal="$(sed -n 's/^start_wal=//p' "$here/base/$first/info")"
[ ${#first_wal} -eq 24 ] || exit 0
removed=0
for file in "$here"/wal/*.gz.age; do
  name="$(basename "$file" .gz.age)"
  [ ${#name} -eq 24 ] || continue
  expr "x${name#????????}" \< "x${first_wal#????????}" >/dev/null || continue
  rm -f "$file" "${file%.gz.age}.sha256"
  removed=$((removed + 1))
done
[ "$removed" -eq 0 ] || say "Removed $removed old WAL files"
