#!/bin/sh
# Writes the request limits that web.conf includes. The image runs this before nginx starts.
set -eu
rate="${WEB_REQUESTS_PER_SECOND:-30}"
case "$rate" in
  *[!0-9]* | 0*)
    echo "WEB_REQUESTS_PER_SECOND must be a whole number above 0, not: $rate" >&2
    exit 1
    ;;
esac
cat >"${LIMITS_FILE:-/tmp/limits.conf}" <<LIMITS
limit_req_zone \$client zone=api:10m rate=${rate}r/s;
limit_req_zone \$login_client zone=login:10m rate=20r/m;
limit_conn_zone \$client zone=open:10m;
LIMITS
