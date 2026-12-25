#!/usr/bin/env bash
# Checks that scripts/dev.sh leaves no web server behind, which would keep its port busy, and that it
# passes on the folder of price files from .env.
# Runs dev.sh on a copy of the scripts with stand-ins for uv, pnpm and Vite, so it needs no ports.

source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

tmp="$(mktemp -d)"
trap 'kill "$(cat "$tmp/web.pid" 2>/dev/null)" 2>/dev/null || true; rm -rf "$tmp"' EXIT

mkdir -p "$tmp/scripts/lib" "$tmp/bin" "$tmp/apps/web/node_modules/.bin"
cp scripts/dev.sh "$tmp/scripts/"
cp scripts/lib/common.sh "$tmp/scripts/lib/"

# The web server: notes its process id and stays up.
printf '#!/bin/sh\necho $$ >"%s/web.pid"\nexec sleep 30\n' "$tmp" >"$tmp/apps/web/node_modules/.bin/vite"
# pnpm runs Vite as its own child, as the real one does.
printf '#!/bin/sh\n"%s/apps/web/node_modules/.bin/vite"\n' "$tmp" >"$tmp/bin/pnpm"
# The API: stops by itself once the web server is up.
printf '#!/bin/sh\nprintenv OPENQUANT_DATA_DIR >"%s/data_dir"\nwhile [ ! -s "%s/web.pid" ]; do sleep 0.1; done\n' \
  "$tmp" "$tmp" >"$tmp/bin/uv"
echo OPENQUANT_DATA_DIR=/from/dotenv >"$tmp/.env"
chmod +x "$tmp/bin/pnpm" "$tmp/bin/uv" "$tmp/apps/web/node_modules/.bin/vite"

(unset OPENQUANT_DATA_DIR MARKET_PROVIDER && PATH="$tmp/bin:$PATH" "$tmp/scripts/dev.sh" >"$tmp/log" 2>&1) || true

if kill -0 "$(cat "$tmp/web.pid")" 2>/dev/null; then
  die "scripts/dev.sh stopped but left the web server running"
fi
say "scripts/dev.sh stops the web server with it"

[ "$(cat "$tmp/data_dir")" = /from/dotenv ] || die "scripts/dev.sh ignores OPENQUANT_DATA_DIR in .env"
say "scripts/dev.sh reads OPENQUANT_DATA_DIR from .env"

grep -qF "made-up companies" "$tmp/log" || die "scripts/dev.sh does not say that the app shows made-up companies"
say "scripts/dev.sh says when .env still has the sample companies"
