#!/usr/bin/env bash
# Goes back to the release before this one. It does not touch the database schema.
exec "$(dirname "$0")/deploy.sh" --rollback "$@"
