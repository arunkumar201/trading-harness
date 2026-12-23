#!/usr/bin/env bash
# Proves that every gate stops the build: plants one violation per gate, each in its own temporary
# worktree, and expects a failure that names it.
#
#   tests/gates/run.sh

source "$(dirname "${BASH_SOURCE[0]}")/../../scripts/lib/common.sh"

case "${1:-}" in
  "") ;;
  -h | --help) usage; exit 0 ;;
  *) die "Unknown option $1. See --help." ;;
esac
need uv "Run scripts/setup.sh first."
need pnpm "Run scripts/setup.sh first."

tmp="$(mktemp -d)"
tree="$tmp/tree"
log="$tmp/log"
cleanup() {
  [ ! -d "$tree" ] || git worktree remove --force "$tree"
  rm -rf "$tmp"
}
trap cleanup EXIT

# HEAD plus uncommitted edits to tracked files, so a gate you just changed is the one tested.
# "stash create" only makes a commit: it touches neither the working tree nor the stash list.
base="$(git stash create)"
base="${base:-HEAD}"

# Built from two halves, so the repo never holds a string that the secret scan stops. The scanner
# knows the first. The second stands alone in a note, where only the shapes in lint.sh find it.
fake_key="AKIA""QJ7RZ2MPLK4XW9TD"
bare_key="AIza""$(printf 'Qj7Rz%.0s' 1 2 3 4 5 6 7)"

failed=""

plant_key() {
  local content
  content="$(<"$1")"
  printf '%s\n' "${content/@FAKE_KEY@/$2}" >"$1"
}

# gate NAME EXPECTED SCRIPT PART: with NAME.patch applied, "SCRIPT PART" must fail and print EXPECTED.
gate() {
  local name=$1 expected=$2 script=$3 part=$4 status=0
  git worktree add --quiet --detach "$tree" "$base"
  git -C "$tree" apply "$ROOT/tests/gates/$name.patch"
  case $name in
    fake-key) plant_key "$tree/gate_planted.py" "$fake_key" ;;
    bare-key) plant_key "$tree/gate_planted.md" "$bare_key" ;;
  esac
  if [ "$part" = web ] &&
    ! pnpm --dir "$tree/apps/web" install --frozen-lockfile --prefer-offline >"$log" 2>&1; then
    status=install
  else
    "$tree/scripts/$script" "$part" >"$log" 2>&1 || status=$?
  fi
  if [ "$status" != 0 ] && [ "$status" != install ] && grep -qF -- "$expected" "$log"; then
    printf 'ok    %s\n' "$name"
  else
    case $status in
      0) printf 'FAIL  %s: scripts/%s %s let the violation through\n' "$name" "$script" "$part" ;;
      install) printf 'FAIL  %s: could not install the web packages\n' "$name" ;;
      *) printf 'FAIL  %s: scripts/%s %s failed, but without "%s"\n' "$name" "$script" "$part" "$expected" ;;
    esac
    tail -n 20 "$log" >&2
    failed="$failed $name"
  fi
  git worktree remove --force "$tree"
}

gate bad-format "unformatted: File would be reformatted" lint.sh python
gate unused-import F401 lint.sh python
gate wrong-type "Incompatible types in assignment" lint.sh python
gate redis-in-core "harness is not allowed to import redis" lint.sh python
gate app-in-package "harness_monitoring is not allowed to import harness_api" lint.sh python
gate fake-key "AWS Access Key" lint.sh secrets
gate bare-key "Looks like a real key in" lint.sh secrets
gate shell-script SC2086 lint.sh infra
gate workflow '"runs-on" section is missing' lint.sh infra
gate no-license "vendor/gate-planted has no LICENSE file" lint.sh licenses
gate failing-test test_gate_planted test.sh python
gate web-format "src/gate-planted.ts" lint.sh web
gate web-lint no-console lint.sh web
gate web-type "error TS2322" lint.sh web

[ -z "$failed" ] || die "These gates did not stop their violation:$failed"
say "Every gate stopped its violation"
