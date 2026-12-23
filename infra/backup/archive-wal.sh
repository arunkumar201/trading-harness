#!/bin/sh
# PostgreSQL's archive_command: archive-wal PATH NAME, run from the data folder.
# A non-zero exit keeps the segment in PostgreSQL, which tries again.
set -eu -o pipefail

if [ ! -f /backup/recipient.pub ]; then
  # Backups were never set up: let PostgreSQL drop the segment. If there are backups, keep it.
  set -- /backup/*/base
  [ ! -e "$1" ]
  exit
fi
# One folder per database cluster: a new, empty database starts its segment names again.
dir="/backup/$(pg_controldata . | sed -n 's/^Database system identifier: *//p')/wal"
mkdir -p "$dir"
sum="$(sha256sum <"$1")"
# Never overwrite. After a crash PostgreSQL may hand over the same segment again.
if [ -f "$dir/$2.gz.age" ]; then
  [ "$sum" = "$(cat "$dir/$2.sha256")" ]
  exit
fi
echo "$sum" >"$dir/$2.sha256"
gzip -c "$1" | age -R /backup/recipient.pub -o "$dir/$2.tmp"
mv "$dir/$2.tmp" "$dir/$2.gz.age"
sync
