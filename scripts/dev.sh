#!/usr/bin/env bash
# Runs the API, market, worker and the web app without Docker, and reloads them when you save a file.
# Uses a local SQLite file and no Redis, unless .env sets DATABASE_URL and REDIS_URL. With a PostgreSQL, core runs too.
#
#   scripts/dev.sh             without Docker
#   scripts/dev.sh --postgres  on a PostgreSQL of its own in Docker, which keeps its data

source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

postgres=false
case "${1:-}" in
  "") ;;
  --postgres) postgres=true ;;
  -h | --help) usage; exit 0 ;;
  *) die "Unknown option $1. See --help." ;;
esac

need uv "Run scripts/setup.sh first."
need node "Run scripts/setup.sh first."
[ -d apps/web/node_modules ] || die "Run scripts/setup.sh first."
mkdir -p data

# scripts/worldmonitor.sh saves the address that containers use. From here it is localhost.
if [ "$(env_get "$ENV_FILE" WORLDMONITOR_URL)" = http://worldmonitor:8080 ]; then
  export WORLDMONITOR_URL="http://localhost:${WM_PORT:-3000}"
fi

if [ -n "$(setting HARNESS_PASSWORD "")" ]; then
  # Sign in on the page. A token would make every call a script's, and a script can't allow trading
  # again after a stop. The API still reads the token from .env.
  unset HARNESS_API_TOKEN
else
  # Vite adds the token to API calls on the server side, so it never reaches the browser.
  HARNESS_API_TOKEN="${HARNESS_API_TOKEN:-$(env_get "$ENV_FILE" HARNESS_API_TOKEN)}"
  export HARNESS_API_TOKEN
fi

# The price store looks for its folder in the environment only, not in .env.
OPENQUANT_DATA_DIR="$(setting OPENQUANT_DATA_DIR "")"
export OPENQUANT_DATA_DIR

# Its own project, so it never touches the database of scripts/start.sh.
dev_db=(--project-name trading-harness-dev --file compose.yaml --file infra/postgres/dev.yaml)
if $postgres; then
  need_docker
  scripts/setup.sh --env-only
  start_database "${dev_db[@]}"
  DATABASE_URL="postgresql://harness_app:$(setting APP_DB_PASSWORD "")@127.0.0.1:$(setting DEV_DB_PORT 5433)/harness"
  export DATABASE_URL
  # As in Docker, only the migrations sign in as the owner of the tables. After a new migration,
  # start this script again.
  DATABASE_URL="postgresql://harness_migrate:$(setting MIGRATION_DB_PASSWORD "")@127.0.0.1:$(setting DEV_DB_PORT 5433)/harness" \
    uv run --all-packages python -m harness_api.migrations || die "The migrations failed."
  export AUTO_MIGRATE=false
  # With a PostgreSQL, core runs, and it alone writes the account.
  CORE_URL="http://127.0.0.1:$(setting CORE_PORT 8001)"
  export CORE_URL
  CORE_SECRET="$(setting CORE_SECRET "")"
  export CORE_SECRET
fi

api=""
web=""
others=""
# shellcheck disable=SC2329 # the trap calls it
finish() {
  trap - EXIT INT TERM
  # shellcheck disable=SC2086 # any of them may be empty
  kill $api $web $others 2>/dev/null || true
  wait 2>/dev/null || true
  if $postgres; then docker compose "${dev_db[@]}" stop postgres >/dev/null 2>&1 || true; fi
}
trap finish EXIT INT TERM

# The web app talks to the API started below, whatever apps/web/.env.local says.
export VITE_DATA_SOURCE="${VITE_DATA_SOURCE:-api}"

# The worker does it.
export RESEARCH_IN_API=false

uv run --all-packages uvicorn harness_api.main:app --port 8000 --reload \
  --reload-dir apps/api --reload-dir packages &
api=$!
# Vite itself, not `pnpm dev`: pnpm runs it as a child that the kill below misses, so it keeps port 3100.
(cd apps/web && exec node_modules/.bin/vite) &
web=$!
# core needs a PostgreSQL, and without one it would only stop with an error. The API then writes the account.
processes="market worker"
case "$(setting DATABASE_URL "")" in postgres*) processes="market core worker" ;; esac
for name in $processes; do
  uv run --all-packages watchfiles --filter python --verbosity warning \
    "python -m harness_api.$name" apps/api/src packages &
  others="$others $!"
done

say "Starting. In a few seconds the app is at http://localhost:3100"
note_made_up
if [ -n "$(setting HARNESS_PASSWORD "")" ]; then say "Sign in with HARNESS_PASSWORD from .env"; fi

# Stop all as soon as one of these two ends. bash 3.2 has no "wait -n".
while kill -0 "$api" 2>/dev/null && kill -0 "$web" 2>/dev/null; do sleep 1; done
die "The API or the web app stopped. Its message is above."
