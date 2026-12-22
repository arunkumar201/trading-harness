#!/usr/bin/env bash
# Gets this computer ready. Safe to run again: it never changes a value you have set.
#
#   scripts/setup.sh             make .env, install the Python and web packages
#   scripts/setup.sh --env-only  make .env only, which is all that Docker needs

source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

env_only=false
case "${1:-}" in
  "") ;;
  --env-only) env_only=true ;;
  -h | --help) usage; exit 0 ;;
  *) die "Unknown option $1. See --help." ;;
esac

need openssl "It creates the passwords for the local database."
if [ ! -f "$ENV_FILE" ]; then
  (umask 077 && cp .env.example "$ENV_FILE")
  say "Made .env from .env.example"
fi
for name in POSTGRES_PASSWORD REDIS_PASSWORD GRAFANA_ADMIN_PASSWORD; do
  env_fill "$ENV_FILE" "$name" "$(random_secret)"
done
say "Local passwords are in .env, which git ignores"
$env_only && exit 0

need uv "See https://docs.astral.sh/uv/getting-started/installation/"
need node "Install Node.js 24."
need pnpm "See https://pnpm.io/installation"
say "Installing Python packages"
uv sync --locked --all-packages
say "Installing web packages"
pnpm --dir apps/web install --frozen-lockfile
say "Ready. Start the app with scripts/start.sh, or scripts/dev.sh to edit code."
