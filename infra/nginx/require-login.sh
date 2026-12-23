#!/bin/sh
# Stops the web container when other computers could reach an app that has no login.
# scripts/start.sh checks this too. This one also covers a plain "docker compose up".
case "${BIND_ADDRESS:-127.0.0.1}" in
  127.* | localhost | ::1) exit 0 ;;
esac
if [ "${LOGIN_SET:-}" = yes ] && [ "${TOKEN_SET:-}" = yes ]; then
  echo "BIND_ADDRESS=$BIND_ADDRESS lets other computers in, but they can sign in over https only: a browser throws the login cookie away on a plain http address. See infra/README.md." >&2
  exit 0
fi
echo "BIND_ADDRESS=$BIND_ADDRESS lets other computers in. Set HARNESS_PASSWORD and HARNESS_API_TOKEN in .env first." >&2
exit 1
