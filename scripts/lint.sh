#!/usr/bin/env bash
# Checks style and types. CI runs the same commands.
#
#   scripts/lint.sh [python|web|infra]        one part, or all of them
#   scripts/lint.sh --fix [python|web|infra]  fix what can be fixed first

source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

fix=false
if [ "${1:-}" = --fix ]; then fix=true; shift; fi

python() {
  need uv "Run scripts/setup.sh first."
  if $fix; then
    uv run --all-packages ruff check --fix .
    uv run --all-packages ruff format .
  fi
  uv run --all-packages ruff check .
  uv run --all-packages ruff format --check .
  local source
  for source in apps/api/src packages/*/src; do
    say "Types: $source"
    uv run --all-packages mypy "$source"
  done
}

web() {
  need pnpm "Run scripts/setup.sh first."
  if $fix; then pnpm --dir apps/web format; fi
  pnpm --dir apps/web format:check
  pnpm --dir apps/web lint
  pnpm --dir apps/web typecheck
}

infra() {
  need uv "Run scripts/setup.sh first."
  uvx --from shellcheck-py==0.12.0.1 shellcheck -x -P SCRIPTDIR scripts/*.sh scripts/lib/*.sh
  uvx --from actionlint-py==1.7.12.25 actionlint
}

case "${1:-all}" in
  python) python ;;
  web) web ;;
  infra) infra ;;
  all) python; web; infra ;;
  -h | --help) usage; exit 0 ;;
  *) die "Unknown part $1. See --help." ;;
esac
say "Lint passed"
