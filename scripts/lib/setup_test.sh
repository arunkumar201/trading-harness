#!/usr/bin/env bash
# Checks what scripts/setup.sh says when a tool is missing or too old, and that a second run leaves
# .env as it was. Runs a copy with stand-ins for uv, Node.js, pnpm and Docker, so it installs nothing.

source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

mkdir -p "$tmp/repo/scripts/lib" "$tmp/bin"
cp scripts/setup.sh "$tmp/repo/scripts/"
cp scripts/lib/common.sh "$tmp/repo/scripts/lib/"
cp .env.example "$tmp/repo/"

# Only these are on PATH, so a tool that this computer has can still be missing.
for tool in awk bash cat cp dirname grep mktemp mv openssl sed tail uname; do
  ln -s "$(command -v "$tool")" "$tmp/bin/$tool"
done

# stub NAME BODY: a stand-in for a tool.
stub() { printf '#!/bin/sh\n%s\n' "$2" >"$tmp/bin/$1"; chmod +x "$tmp/bin/$1"; }

setup() { PATH="$tmp/bin" "$BASH" "$tmp/repo/scripts/setup.sh" >"$tmp/log" 2>&1; }

# refuses TEXT...: setup.sh stops, and its message has every TEXT.
refuses() {
  local text
  if setup; then die "scripts/setup.sh went on without: $*"; fi
  for text in "$@"; do
    grep -qF -- "$text" "$tmp/log" || die "scripts/setup.sh stopped without naming \"$text\":
$(cat "$tmp/log")"
  done
}

refuses "Git: https://" "uv: https://" "Node.js 24: https://" "pnpm 10: https://"

ln -s "$(command -v git)" "$tmp/bin/git"
stub uv 'exit 0'
stub docker 'exit 1'
stub pnpm 'echo 10.28.0'
refuses "Node.js 24: https://"

# The version check asks node itself, so the stand-in answers for an old one.
# shellcheck disable=SC2016 # the stand-in expands $1, not this script
stub node '[ "$1" != --version ] || echo v20.1.0; [ "$1" = --version ]'
refuses "v20.1.0" "https://nodejs.org"

stub node 'exit 0'
stub pnpm 'echo 9.15.0'
refuses "9.15.0" "https://pnpm.io"

stub pnpm 'echo 10.28.0'
env GIT_CONFIG_GLOBAL=/dev/null git init --quiet "$tmp/repo"
printf 'GEMINI_API_KEY=mine\nPOSTGRES_PASSWORD=mine too\n' >"$tmp/repo/.env"
setup || die "scripts/setup.sh failed with every tool there: $(cat "$tmp/log")"
grep -qF "Docker is not running" "$tmp/log" || die "scripts/setup.sh did not say that Docker is not running"
grep -qx "GEMINI_API_KEY=mine" "$tmp/repo/.env" || die "scripts/setup.sh changed a value that was set"
grep -qx "POSTGRES_PASSWORD=mine too" "$tmp/repo/.env" || die "scripts/setup.sh changed a password that was set"
grep -Eq '^HARNESS_PASSWORD=.+' "$tmp/repo/.env" || die "scripts/setup.sh made no password"
cp "$tmp/repo/.env" "$tmp/first"
setup || die "The second scripts/setup.sh failed: $(cat "$tmp/log")"
cmp "$tmp/first" "$tmp/repo/.env" || die "The second scripts/setup.sh changed .env"
say "scripts/setup.sh names what is missing and keeps .env"
