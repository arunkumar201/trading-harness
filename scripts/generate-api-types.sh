#!/usr/bin/env bash
# Writes the web app's types from the API's own schema. Run it after any change to the API's shapes.
#
#   scripts/generate-api-types.sh          write apps/web/src/api/schema.gen.ts
#   scripts/generate-api-types.sh --check  only say whether that file is current

source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

check=false
case "${1:-}" in
  "") ;;
  --check) check=true ;;
  -h | --help) usage; exit 0 ;;
  *) die "Unknown option $1. See --help." ;;
esac

need uv "Run scripts/setup.sh first."
need pnpm "Run scripts/setup.sh first."

types=apps/web/src/api/schema.gen.ts
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

uv run --all-packages python -m harness_api.openapi > "$work/openapi.json"
pnpm --dir apps/web exec openapi-typescript "$work/openapi.json" --output "$work/schema.gen.ts" >&2

if ! $check; then
  cp "$work/schema.gen.ts" "$types"
  say "Wrote $types"
elif ! diff -u "$types" "$work/schema.gen.ts" >&2; then
  die "$types is out of date. Run scripts/generate-api-types.sh and commit the result."
fi
