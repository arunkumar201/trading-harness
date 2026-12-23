#!/usr/bin/env bash
# Runs the tests. They need no keys and no internet.
#
#   scripts/test.sh          everything
#   scripts/test.sh python   the API and the packages
#   scripts/test.sh web      the web app
#   scripts/test.sh vendor   the copied projects, with their own tests
#   scripts/test.sh e2e      the web app in a real browser
#   scripts/test.sh crash    kills core in a replayed day, 10 times or as in: crash --kills 100
#   scripts/test.sh parity   the same sessions in a backtest and in core give the same orders

source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

python() {
  each apps/api packages/*
}

vendor() {
  each vendor/* vendor/*/*
  # A copied project that keeps its tests somewhere else must not pass by being left out.
  local tests missed=""
  while IFS= read -r tests; do
    [ -f "${tests%/tests}/pyproject.toml" ] && continue
    missed="$missed
  $tests"
  done < <(find vendor -maxdepth 4 -type d -name tests -not -path '*/node_modules/*' -not -path '*/.venv/*' 2>/dev/null)
  [ -z "$missed" ] || die "These tests did not run, because the folder above has no pyproject.toml:$missed"
}

# One run per folder: each has its own pytest settings and conftest.py.
each() {
  need uv "Run scripts/setup.sh first."
  local folder
  for folder in "$@"; do
    [ -f "$folder/pyproject.toml" ] && [ -d "$folder/tests" ] || continue
    say "Tests: $folder"
    # --locked fails for a folder that is not in the root uv.lock, instead of testing it on its own
    # with other versions and without our packages. -rs names every skipped test.
    (cd "$folder" && uv run --locked --all-packages pytest -rs)
  done
}

web() {
  need pnpm "Run scripts/setup.sh first."
  pnpm --dir apps/web test
}

# Builds the app and drives it with sample data. Once per computer, first run:
# pnpm --dir apps/web exec playwright install --with-deps chromium
e2e() {
  need pnpm "Run scripts/setup.sh first."
  pnpm --dir apps/web test:e2e
}

# Needs Docker, and a few minutes. Not part of "everything".
crash() {
  need uv "Run scripts/setup.sh first."
  uv run --locked --all-packages pytest tests/crash "$@"
}

# Needs Docker. Not part of "everything".
parity() {
  need uv "Run scripts/setup.sh first."
  uv run --locked --all-packages pytest tests/parity "$@"
}

case "${1:-all}" in
  python) python ;;
  web) web ;;
  vendor) vendor ;;
  e2e) e2e ;;
  crash) shift; crash "$@" ;;
  parity) shift; parity "$@" ;;
  all) python; vendor; web ;;
  -h | --help) usage; exit 0 ;;
  *) die "Unknown part $1. See --help." ;;
esac
say "Tests passed"
