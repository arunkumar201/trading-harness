#!/usr/bin/env bash
# Prints the log lines of one trace, from every process, in time order.
# Every reply of the API has the id in its X-Request-ID header.
#
#   scripts/trace.sh TRACE_ID            from the app in Docker
#   scripts/trace.sh TRACE_ID FILE...    from log files, such as what scripts/dev.sh printed

source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

case "${1:-}" in
  "" | -h | --help) usage; exit 0 ;;
esac
id=$1
shift
[[ "$id" =~ ^[A-Za-z0-9._-]{8,64}$ ]] || die "$id can't be a trace id."

if [ $# -gt 0 ]; then
  cat -- "$@" || die "Could not read every file."
else
  need_docker
  [ -f "$ENV_FILE" ] || die "There is no .env, so nothing was started from this folder."
  docker compose logs --no-color --no-log-prefix api market core worker
fi |
  # Each line starts with its time in UTC, so sorting the text puts them in order.
  { grep -F -e "\"trace_id\":\"$id\"" || true; } | LC_ALL=C sort |
  awk '{ print } END { if (!NR) { print "No log line has this trace id." > "/dev/stderr"; exit 1 } }'
