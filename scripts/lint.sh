#!/usr/bin/env bash
# Checks style and types. CI runs the same commands.
#
#   scripts/lint.sh [python|web|infra|secrets]  one part, or all of them
#   scripts/lint.sh --fix [python|web]          fix what can be fixed first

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
  # The rules are in .importlinter: which package may import which.
  uv run --all-packages --with import-linter==2.18 lint-imports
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
  uvx --from shellcheck-py==0.12.0.1 shellcheck -x -P SCRIPTDIR scripts/*.sh scripts/lib/*.sh .githooks/pre-commit
  uvx --from actionlint-py==1.7.12.25 actionlint
}

# Looks for keys and passwords in every file that git tracks or would add.
# If a finding is not a secret, end that line with: pragma: allowlist secret
secrets() {
  need uv "Run scripts/setup.sh first."
  git ls-files -z --cached --others --exclude-standard -- ':!:*.lock' ':!:*lock.yaml' ':!:*.svg' ':!:vendor' |
    while IFS= read -r -d '' file; do if [ -f "$file" ]; then printf '%s\0' "$file"; fi; done |
    xargs -0 uvx --from detect-secrets==1.5.0 detect-secrets-hook --
}

case "${1:-all}" in
  python) python ;;
  web) web ;;
  infra) infra ;;
  secrets) secrets ;;
  all) python; web; infra; secrets ;;
  -h | --help) usage; exit 0 ;;
  *) die "Unknown part $1. See --help." ;;
esac
say "Lint passed"
