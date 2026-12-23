#!/usr/bin/env bash
# Checks style and types. CI runs the same commands.
#
#   scripts/lint.sh [python|web|infra|secrets|licenses]  one part, or all of them
#   scripts/lint.sh --fix [python|web]                   fix what can be fixed first
#   scripts/lint.sh secrets --staged                     only what you are about to commit

source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

fix=false
staged=false
snapshot=""
if [ "${1:-}" = --fix ]; then fix=true; shift; fi
if [ "${2:-}" = --staged ]; then staged=true; fi

python() {
  need uv "Run scripts/setup.sh first."
  if $fix; then
    uv run --all-packages ruff check --fix .
    uv run --all-packages ruff format .
  fi
  # The rules are in .importlinter: which package may import which. First, because a banned import is
  # often an unused or an unknown one too, and those messages don't name the rule.
  uv run --all-packages --with import-linter==2.18 lint-imports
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
  scripts/generate-api-types.sh --check
  if $fix; then pnpm --dir apps/web format; fi
  pnpm --dir apps/web format:check
  pnpm --dir apps/web lint
  pnpm --dir apps/web typecheck
}

infra() {
  need uv "Run scripts/setup.sh first."
  uvx --from shellcheck-py==0.12.0.1 shellcheck -x -P SCRIPTDIR \
    scripts/*.sh scripts/lib/*.sh .githooks/pre-commit infra/nginx/*.sh infra/postgres/*.sh infra/deploy/*.sh \
    infra/backup/*.sh
  uvx --from actionlint-py==1.7.12.25 actionlint
}

# Looks for keys and passwords in every file that git tracks or would add, and in past commits.
# If a finding is not a secret, end that line with: pragma: allowlist secret
secrets() {
  need uv "Run scripts/setup.sh first."
  if $staged; then
    # Read what git will commit, which can differ from the file on disk.
    snapshot="$(mktemp -d)"
    trap 'rm -rf "$snapshot"' EXIT
    git diff --cached --name-only --diff-filter=ACMR -z | git checkout-index -z --stdin --prefix="$snapshot/"
  fi
  scan ':!:**/tests/**' ':!:**/*.test.ts*'
  # Tests hold made-up passwords, so there only the shapes of real keys count.
  scan ':(glob)**/tests/**' ':(glob)**/*.test.ts*' -- \
    --disable-plugin KeywordDetector --disable-plugin BasicAuthDetector
  key_shapes
}

# scan GIT_PATHS... [-- DETECT_SECRETS_OPTIONS...]
scan() {
  local paths=()
  while [ $# -gt 0 ] && [ "$1" != -- ]; do paths+=("$1"); shift; done
  [ $# -eq 0 ] || shift
  paths+=(':!:*.lock' ':!:*lock.yaml' ':!:*.svg' ':!:vendor')
  if $staged; then
    git diff --cached --name-only --diff-filter=ACMR -z -- "${paths[@]}"
  else
    git ls-files -z --cached --others --exclude-standard -- "${paths[@]}"
  fi |
    (
      cd "${snapshot:-.}"
      while IFS= read -r -d '' file; do if [ -f "$file" ]; then printf '%s\0' "$file"; fi; done |
        xargs -0 uvx --from detect-secrets==1.5.0 detect-secrets-hook "$@" --
    )
}

# The scanner above misses a key that stands alone, as in a note or a comment, and never looks at
# past commits. Real keys have shapes that can be searched for. Only file names are printed.
key_shapes() {
  local shapes found where=--untracked
  shapes='AIza[0-9A-Za-z_-]{35}|AQ\.[0-9A-Za-z_-]{40,}|gh[pousr]_[0-9A-Za-z]{36}|github_pat_[0-9A-Za-z_]{60,}'
  shapes="$shapes|sk-(proj-|ant-)?[0-9A-Za-z_-]{40,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----"
  if $staged; then where=--cached; fi
  found="$(git grep $where -nIE -e "$shapes" -- . ':!:vendor' ':!:*lock*' |
    grep -v 'pragma: allowlist secret' | cut -d: -f1,2 || true)"
  [ -z "$found" ] || die "Looks like a real key in:
$found"
  $staged && return 0
  found="$(git log --format='commit %h' -G "$shapes" HEAD -- . ':!:vendor' ':!:*lock*')"
  [ -z "$found" ] || die "A past commit added or removed something shaped like a key. Change that key, then see:
$found"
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
