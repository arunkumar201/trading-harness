# Shared by every script here. Written for bash 3.2, the version macOS ships.
# shellcheck shell=bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="$ROOT/.env"
export ENV_FILE
cd "$ROOT"

say() { printf '==> %s\n' "$*"; }
die() { printf 'Error: %s\n' "$*" >&2; exit 1; }
need() { command -v "$1" >/dev/null 2>&1 || die "$1 is not installed. $2"; }

# Prints a script's own header comment as its help text.
usage() { sed -n '2,/^$/s/^# \{0,1\}//p' "$0"; }

need_docker() {
  need docker "Install Docker Desktop on a Mac, or Docker Engine with the Compose plugin on Linux."
  docker compose version >/dev/null 2>&1 || die "Docker Compose v2 is missing. Update Docker."
  docker info >/dev/null 2>&1 || die "Docker is not running. Start it and try again."
}

# The app and WorldMonitor are two Compose projects that meet on this network.
ensure_network() {
  docker network inspect trading-harness-integrations >/dev/null 2>&1 ||
    docker network create trading-harness-integrations >/dev/null
}

# start_database [COMPOSE_OPTIONS...]: starts PostgreSQL and adds the roles that an older database lacks.
start_database() {
  docker compose "$@" up --detach --wait postgres || die "PostgreSQL did not start."
  # Through stdin: a container that was already running may still hold the old copy of the file.
  docker compose "$@" exec -T postgres sh <infra/postgres/roles.sh >/dev/null ||
    die "Could not make the database roles. Look at: docker compose logs postgres"
}

# env_get FILE NAME: the value as written, without running the file as code.
env_get() { [ ! -f "$1" ] || sed -n "s/^$2=//p" "$1" | tail -n 1; }

# env_fill FILE NAME VALUE: sets NAME, but never replaces a value that is already there.
env_fill() {
  local file=$1 name=$2 value=$3 tmp
  [ -z "$(env_get "$file" "$name")" ] || return 0
  tmp="$(mktemp "$file.XXXXXX")" # mktemp makes it readable by this user only
  if grep -q "^$name=" "$file"; then
    NAME="$name" VALUE="$value" awk '
      index($0, ENVIRON["NAME"] "=") == 1 { print ENVIRON["NAME"] "=" ENVIRON["VALUE"]; next }
      { print }' "$file" >"$tmp"
  else
    { cat "$file"; printf '%s=%s\n' "$name" "$value"; } >"$tmp"
  fi
  mv "$tmp" "$file"
}

# env_set FILE NAME VALUE: sets NAME, also when it has a value.
env_set() {
  local file=$1 name=$2 value=$3 tmp
  tmp="$(mktemp "$file.XXXXXX")"
  { sed "/^$name=/d" "$file"; printf '%s=%s\n' "$name" "$value"; } >"$tmp"
  mv "$tmp" "$file"
}

random_secret() { openssl rand -hex 32; }

# An .env from before keeps its made-up companies: say so, and never change it.
note_made_up() {
  [ "$(setting MARKET_PROVIDER synthetic)" != synthetic ] ||
    say "Note: the app shows made-up companies and prices. For real stocks, set MARKET_PROVIDER=bhavcopy in .env."
}

# setting NAME DEFAULT: the shell wins over .env, as it does for Compose.
setting() {
  local value=${!1:-}
  [ -n "$value" ] || value="$(env_get "$ENV_FILE" "$1")"
  printf '%s' "${value:-$2}"
}
