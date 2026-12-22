#!/usr/bin/env bash
# Runs the tests. They need no keys and no internet.
#
#   scripts/test.sh          everything
#   scripts/test.sh python   the API and the packages
#   scripts/test.sh web      the web app

source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

python() {
  need uv "Run scripts/setup.sh first."
  # One run per package: each has its own pytest settings and conftest.py.
  local folder
  for folder in apps/api packages/*; do
    [ -d "$folder/tests" ] || continue
    say "Tests: $folder"
    (cd "$folder" && uv run --all-packages pytest)
  done
}

web() {
  need pnpm "Run scripts/setup.sh first."
  pnpm --dir apps/web test
}

case "${1:-all}" in
  python) python ;;
  web) web ;;
  all) python; web ;;
  -h | --help) usage; exit 0 ;;
  *) die "Unknown part $1. See --help." ;;
esac
say "Tests passed"
