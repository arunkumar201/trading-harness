#!/usr/bin/env bash
# Checks style and types. CI runs the same commands.
#
#   scripts/lint.sh [python|web|infra|secrets|licenses]  one part, or all of them
#   scripts/lint.sh --fix [python|web]                   fix what can be fixed first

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
  scan ':!:**/tests/**' ':!:**/*.test.ts*'
  # Tests hold made-up passwords, so there only the shapes of real keys count.
  scan ':(glob)**/tests/**' ':(glob)**/*.test.ts*' -- \
    --disable-plugin KeywordDetector --disable-plugin BasicAuthDetector
}

# scan GIT_PATHS... [-- DETECT_SECRETS_OPTIONS...]
scan() {
  local paths=()
  while [ $# -gt 0 ] && [ "$1" != -- ]; do paths+=("$1"); shift; done
  [ $# -eq 0 ] || shift
  git ls-files -z --cached --others --exclude-standard -- "${paths[@]}" \
    ':!:*.lock' ':!:*lock.yaml' ':!:*.svg' ':!:vendor' |
    while IFS= read -r -d '' file; do if [ -f "$file" ]; then printf '%s\0' "$file"; fi; done |
    xargs -0 uvx --from detect-secrets==1.5.0 detect-secrets-hook "$@" --
}

# Copied projects in vendor/ skip our style and type checks. They must have a license we may use.
licenses() {
  local folder name bad=0
  for folder in vendor/*/; do
    [ -d "$folder" ] || continue
    name="$(basename "$folder")"
    if ! ls "$folder"LICENSE* >/dev/null 2>&1; then
      echo "vendor/$name has no LICENSE file" >&2
      bad=1
    fi
    if ! grep -q "\`${name}[/\`]" vendor/README.md; then
      echo "vendor/README.md does not say where vendor/$name comes from" >&2
      bad=1
    fi
  done
  # GPL and AGPL would force our own code open. "AGPL" alone may just be mentioned, so look for
  # the license text itself and for SPDX tags.
  if git grep -IliE 'GNU (AFFERO |LESSER )?GENERAL PUBLIC LICENSE|SPDX-License-Identifier:.*GPL' -- vendor >&2; then
    echo "The files above are under a GPL license. Run that project as a separate service instead." >&2
    bad=1
  fi
  [ "$bad" = 0 ] || die "License check failed"
}

case "${1:-all}" in
  python) python ;;
  web) web ;;
  infra) infra ;;
  secrets) secrets ;;
  licenses) licenses ;;
  all) python; web; infra; secrets; licenses ;;
  -h | --help) usage; exit 0 ;;
  *) die "Unknown part $1. See --help." ;;
esac
say "Lint passed"
