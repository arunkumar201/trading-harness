#!/bin/sh
# schedule-backups: takes a base backup every day at BACKUP_AT (IST), copies the backups to another place
# every 15 minutes when BACKUP_COPY_TO is set, and serves metrics.
# One that was missed, because the computer was off, is taken at the next start.
set -u -o pipefail

root="${BACKUP_ROOT:-/backup}"
web="${METRICS_ROOT:-/tmp/www}"
port="${METRICS_PORT:-8005}"
at="${BACKUP_AT:-02:00}"

log() { printf '{"ts":"%s","level":"%s","event":"%s","process":"backup"}\n' "$(date -u +%FT%TZ)" "$1" "$2"; }

case "$at" in
  off) minutes="" ;;
  [01][0-9]:[0-5][0-9] | 2[0-3]:[0-5][0-9])
    hour="${at%:*}"
    minute="${at#*:}"
    minutes=$((${hour#0} * 60 + ${minute#0}))
    ;;
  *) echo "BACKUP_AT must be a time such as 02:00, or off, not: $at" >&2; exit 1 ;;
esac

newest_backup() { cat "$root"/*/base/*/info 2>/dev/null | sed -n 's/^end_epoch=//p' | sort -n | tail -n 1; }

# The last moment at which a backup was due. IST is 19800 seconds ahead of UTC, all year.
last_due() {
  now="$(date +%s)"
  ist=$((now + 19800))
  due=$((ist - ist % 86400 - 19800 + minutes * 60))
  [ "$due" -le "$now" ] || due=$((due - 86400))
  echo "$due"
}

# gauge NAME VALUE HELP
gauge() { printf '# HELP %s %s\n# TYPE %s gauge\n%s %s\n' "$1" "$3" "$1" "$1" "$2"; }

metrics() {
  newest="$(newest_backup)"
  # Left out while PostgreSQL is away, which has an alert of its own.
  failing="$(psql -X -U harness -d harness -Atc "select (last_failed_time is not null
    and last_failed_time > coalesce(last_archived_time, '-infinity'))::int from pg_stat_archiver" 2>/dev/null)"
  {
    gauge backup_last_success_timestamp_seconds "${newest:-0}" "When the newest base backup ended, 0 if there is none"
    [ -z "$failing" ] || gauge backup_archive_failing "$failing" "1 while PostgreSQL can't archive its newest changes"
    [ -z "${BACKUP_COPY_TO:-}" ] || gauge backup_copy_last_success_timestamp_seconds \
      "$(cat "$root/.copied-at" 2>/dev/null || echo 0)" "When the backups were last copied to another place, 0 if never"
  } >"$web/metrics.new"
  mv "$web/metrics.new" "$web/metrics"
}

mkdir -p "$web"
metrics
busybox-extras httpd -p "$port" -h "$web" || exit 1
[ -f "$root/recipient.pub" ] || log warning backups_need_a_key # scripts/backup.sh makes it
log info backup_schedule_started

tried=0
copied=0
while :; do
  now="$(date +%s)"
  if [ -f "$root/recipient.pub" ]; then
    newest="$(newest_backup)"
    if [ -n "$minutes" ] && [ "${newest:-0}" -lt "$(last_due)" ] && [ $((now - tried)) -ge 900 ]; then
      tried=$now
      if take-backup; then
        log info backup_done
        copied=0
      else
        log error backup_failed
      fi
    fi
    if [ -n "${BACKUP_COPY_TO:-}" ] && [ $((now - copied)) -ge 900 ]; then
      copied=$now
      copy-backups || log error backup_copy_failed
    fi
  fi
  metrics
  sleep 60
done
