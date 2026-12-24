#!/bin/sh
# copy-backups: copies the encrypted backups to BACKUP_COPY_TO, a place that rclone knows.
# copy-backups --fetch brings them back, for a restore on a new computer.
# The key is never in this folder, so whoever keeps the copy can't read it.
set -eu

root="${BACKUP_ROOT:-/backup}"
to="${BACKUP_COPY_TO:-}"
keep_days="${BACKUP_COPY_KEEP_DAYS:-0}"
[ -n "$to" ] || { echo "Error: BACKUP_COPY_TO is not set." >&2; exit 1; }
case "$keep_days" in *[!0-9]*) echo "Error: BACKUP_COPY_KEEP_DAYS must be a whole number." >&2; exit 1 ;; esac

copy() { rclone --config "${RCLONE_CONF:-/etc/rclone.conf}" --log-level NOTICE --stats 0 "$@"; }

# --ignore-existing: a copied file is never written again, so damage here can't spread to the good copy.
if [ "${1:-}" = --fetch ]; then
  copy copy --ignore-existing "$to" "$root"
  chown -R postgres "$root"
  exit 0
fi
copy copy --ignore-existing --exclude '*.tmp' --exclude 'part-*/**' --exclude '/.*' "$root" "$to"
date +%s >"$root/.copied-at"

# Old ones go only while new ones arrive: with no backup in the last two days nothing is deleted there.
[ "$keep_days" -gt 0 ] || exit 0
newest="$(cat "$root"/*/base/*/info 2>/dev/null | sed -n 's/^end_epoch=//p' | sort -n | tail -n 1)"
if [ $((${newest:-0} + 172800)) -gt "$(date +%s)" ]; then
  copy delete --min-age "${keep_days}d" --include '/*/base/**' --include '/*/wal/*' "$to"
fi
