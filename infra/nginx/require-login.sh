#!/bin/sh
# Stops the web container when other computers could reach an app that has no login.
# scripts/start.sh checks this too. This one also covers a plain "docker compose up".
is_local() { case "$1" in 127.* | localhost | ::1) true ;; *) false ;; esac; }
web="${BIND_ADDRESS:-127.0.0.1}"
https="${HTTPS_BIND_ADDRESS:-127.0.0.1}"
if is_local "$web" && is_local "$https"; then exit 0; fi
if [ "${LOGIN_SET:-}" = yes ] && [ "${TOKEN_SET:-}" = yes ]; then
  is_local "$web" || echo "BIND_ADDRESS=$web lets other computers in, but they can sign in over https only: a browser throws the login cookie away on a plain http address. See infra/README.md." >&2
  exit 0
fi
echo "BIND_ADDRESS=$web and HTTPS_BIND_ADDRESS=$https let other computers in. Set HARNESS_PASSWORD and HARNESS_API_TOKEN in .env first." >&2
exit 1
