#!/bin/sh
# Stops the web container when other computers could reach an app that has no login.
# scripts/start.sh checks this too. This one also covers a plain "docker compose up".
case "${BIND_ADDRESS:-127.0.0.1}" in
  127.* | localhost | ::1) exit 0 ;;
esac
[ "${LOGIN_SET:-}" = yes ] && [ "${TOKEN_SET:-}" = yes ] && exit 0
echo "BIND_ADDRESS=$BIND_ADDRESS lets other computers in. Set HARNESS_PASSWORD and HARNESS_API_TOKEN in .env first." >&2
exit 1
