#!/usr/bin/env bash
# Gets this computer ready. Safe to run again: it never changes a value you have set.
#
#   scripts/setup.sh             make .env, install the packages, turn on the commit checks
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
  if docker volume inspect trading-harness_postgres-data >/dev/null 2>&1; then
    say "Note: a database from an earlier .env still exists and has another password."
    say "Put that .env back, or run scripts/stop.sh --delete-data to start empty."
  fi
fi
# The login too: in Docker the browser reaches the API through nginx, which the API doesn't treat
# as this computer, so with no password every call from the web app is refused.
for name in POSTGRES_PASSWORD APP_DB_PASSWORD MIGRATION_DB_PASSWORD MONITOR_DB_PASSWORD REDIS_PASSWORD GRAFANA_ADMIN_PASSWORD \
  HARNESS_PASSWORD HARNESS_API_TOKEN CORE_SECRET TWO_STEP_SECRET ALERT_TARGETS_SECRET \
  BROKER_TOKENS_SECRET; do
  env_fill "$ENV_FILE" "$name" "$(random_secret)"
done
say "Passwords are in .env, which git ignores. Sign in to the app with HARNESS_PASSWORD"
$env_only && exit 0

# List everything that is missing at once, not one per run.
missing=""
want() { missing="$missing
  - $1"; }
command -v git >/dev/null 2>&1 || want "Git: https://git-scm.com/downloads"
command -v uv >/dev/null 2>&1 || want "uv: https://docs.astral.sh/uv/getting-started/installation/"
if ! command -v node >/dev/null 2>&1; then
  want "Node.js 24: https://nodejs.org/en/download"
elif ! node -e 'const [a, b] = process.versions.node.split(".").map(Number); process.exit(a > 22 || (a === 22 && b >= 12) ? 0 : 1)'; then
  want "Node.js 22.12 or newer, 24 is best. This computer has $(node --version): https://nodejs.org/en/download"
fi
if ! command -v pnpm >/dev/null 2>&1; then
  want "pnpm 10: https://pnpm.io/installation"
else
  pnpm_version="$(pnpm --version 2>/dev/null || true)"
  [ "${pnpm_version%%.*}" -ge 10 ] 2>/dev/null ||
    want "pnpm 10 or newer. This computer has ${pnpm_version:-one that does not start}: https://pnpm.io/installation"
fi
[ -z "$missing" ] || die "Install these, then run scripts/setup.sh again:$missing"

say "Installing Python packages (uv also gets the right Python)"
uv sync --locked --all-packages
if [ "$(uname)" = Darwin ] && ! uv run --no-sync python -c "import lightgbm" >/dev/null 2>&1; then
  say "Note: forecasts need one more library on a Mac. Run: brew install libomp"
fi

say "Installing web packages"
pnpm --dir apps/web install --frozen-lockfile

if [ -z "$(git config core.hooksPath || true)" ]; then
  git config core.hooksPath .githooks
  say "Turned on the checks that run before each commit"
elif [ "$(git config core.hooksPath)" != .githooks ]; then
  say "Note: you use your own Git hooks folder, so .githooks/pre-commit won't run by itself."
fi

docker info >/dev/null 2>&1 || say "Note: Docker is not running. scripts/start.sh needs it, scripts/dev.sh doesn't."
say "Ready. Run scripts/dev.sh to write code, or scripts/start.sh for the whole app in Docker."
