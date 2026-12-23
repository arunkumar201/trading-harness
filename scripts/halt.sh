#!/usr/bin/env bash
# Stops all paper trading and cancels the working orders. Needs only the core process: no web app,
# API, Redis or AI model. It can't start trading again: see docs/runbooks/kill-switch.md.
#
#   scripts/halt.sh "reason"   0: halted. 3: core didn't answer, and a halt file waits for it. 1: failed

source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

case "${1:-}" in
  -h | --help) usage; exit 0 ;;
esac

# Every core on this computer is told: the one of scripts/dev.sh and the one in Docker.
halted=0
waiting=0
failed=0
count() {
  case "$1" in
    0) halted=1 ;;
    3) waiting=1 ;;
    *) failed=1 ;;
  esac
}
command=(-m harness_api.core.halt "$*")

run_dir="$(setting CORE_RUN_DIR data/run)"
if [ -S "$run_dir/core.sock" ]; then
  say "The core of scripts/dev.sh"
  status=0
  CORE_RUN_DIR="$run_dir" .venv/bin/python "${command[@]}" || status=$?
  count "$status"
fi

# With a core in dev and none in Docker, Docker has nothing to stop.
if [ "$halted$waiting$failed" = 000 ] || [ -n "$(docker compose ps --all --quiet core 2>/dev/null || true)" ]; then
  say "The core in Docker"
  status=0
  docker compose exec -T core python "${command[@]}" || status=$?
  if [ "$status" != 0 ] && [ "$status" != 3 ]; then
    # It isn't running. Another container leaves the halt file, which core finds when it starts.
    say "core isn't running. Leaving the halt file for its next start"
    status=0
    docker compose run --rm --no-deps -T core python "${command[@]}" || status=$?
  fi
  count "$status"
fi

[ "$failed" = 0 ] || die "NOT HALTED everywhere: see above, and \"If the script fails\" in docs/runbooks/kill-switch.md"
[ "$waiting" = 0 ] || exit 3
