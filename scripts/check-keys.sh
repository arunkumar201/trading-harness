#!/usr/bin/env bash
# Asks each service whether it takes its key in .env, with one call that only reads. It prints a line
# for each, with ok, missing, refused or unreachable, and never a key. It needs no running app.
#
#   scripts/check-keys.sh    ends with an error when a key is refused or a service is unreachable
#
# docs/runbooks/real-data.md says what each line means.

source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

case "${1:-}" in
  "") ;;
  -h | --help) usage; exit 0 ;;
  # Not repeated: somebody may pass a key.
  *) die "This command takes no options. See --help." ;;
esac

need python3 "Install Python 3."
exec python3 scripts/lib/check_keys.py "$ENV_FILE"
