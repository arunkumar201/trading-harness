#!/bin/sh
# unpack-backup CLUSTER BASE START_WAL: fills a new, empty volume, ready for recovery.
# Everything is decrypted here, before PostgreSQL starts: age refuses a file with any change in it,
# and a bad WAL file met during recovery would look like the end of the archive.
set -eu -o pipefail
cluster="/backup/$1" base="/backup/$1/base/$2" start=$3
wal_dir=/var/lib/postgresql/restore-wal

open() {
  age -d -i /key "$1" | gzip -dc || {
    echo "DAMAGED: ${1#/backup/} (changed, cut short, or made with another key)" >&2
    exit 3
  }
}

mkdir -p "$PGDATA" "$wal_dir"
open "$base/base.tar.gz.age" | tar -xf - -C "$PGDATA"
if [ -f "$base/files.tar.gz.age" ]; then open "$base/files.tar.gz.age" | tar -xf - -C /files; fi

for file in "$cluster"/wal/*.gz.age; do
  [ -f "$file" ] || continue
  name="$(basename "$file" .gz.age)"
  # Names are 8 characters of timeline, then the position. Older than the base backup: not needed.
  case "$name" in
    *.history) ;;
    *) expr "x${name#????????}" \< "x${start#????????}" >/dev/null && continue ;;
  esac
  open "$file" >"$wal_dir/$name"
done

# A hole in the archive would end a restore early without a word. 256 segments make one log.
previous=""
positions="$(cd "$wal_dir" && for name in *; do [ ${#name} -ne 24 ] || echo "${name#????????}"; done | sort -u)"
for position in $positions; do
  number=$((0x$(echo "$position" | cut -c1-8) * 256 + 0x$(echo "$position" | cut -c9-16)))
  if [ -n "$previous" ] && [ "$number" -ne $((previous + 1)) ]; then
    echo "MISSING: a WAL file before $position in $1/wal" >&2
    exit 3
  fi
  previous=$number
done

touch "$PGDATA/recovery.signal"
chmod 700 "$PGDATA"
chown -R postgres:postgres /var/lib/postgresql
