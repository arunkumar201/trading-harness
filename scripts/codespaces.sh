#!/usr/bin/env bash
# Starts the app in a GitHub Codespace. .devcontainer/devcontainer.json runs it: see docs/codespaces.md.
#
#   scripts/codespaces.sh            make .env and the sign-in page, then build and start the app
#   scripts/codespaces.sh --prepare  make .env and the sign-in page only

source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

prepare_only=false
case "${1:-}" in
  "") ;;
  --prepare) prepare_only=true ;;
  -h | --help) usage; exit 0 ;;
  *) die "Unknown option $1. See --help." ;;
esac

if [ "${CODESPACES:-}" != true ]; then
  say "This is not a GitHub Codespace, so there is nothing to do. Use scripts/start.sh."
  exit 0
fi
[ -n "${CODESPACE_NAME:-}" ] && [ -n "${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN:-}" ] ||
  die "GitHub did not say what this codespace is called, so the app's address is unknown."

fresh=false
[ -f "$ENV_FILE" ] || fresh=true
scripts/setup.sh --env-only
# A codespace is for trying the app, so it starts on made-up prices. A later choice in .env stays.
if $fresh; then
  env_set "$ENV_FILE" MARKET_PROVIDER synthetic
  env_set "$ENV_FILE" DAILY_PRICES sample
fi
port="$(setting WEB_PORT 3100)"
app="https://$CODESPACE_NAME-$port.$GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN"
# The API refuses a sign-in from an address it doesn't know. This one differs per codespace, and
# GitHub's port forwarding may name localhost in its place.
env_set "$ENV_FILE" CORS_ORIGINS "http://localhost:$port,https://localhost:$port,http://127.0.0.1:$port,$app"

# Git ignores data/. The password goes in this file only: what a script prints ends up in GitHub's log.
page=data/open-the-app.md
mkdir -p data
(
  umask 077
  cat >"$page.new" <<PAGE
# Open the app

1. The first start takes several minutes. If the page says that it isn't working, wait and reload it.
2. Open [the app]($app) and leave the name empty. Only your own GitHub account can open this address.
3. Copy the password:

\`\`\`text
$(env_get "$ENV_FILE" HARNESS_PASSWORD)
\`\`\`

Prices are made up, and no real orders are placed. Stop the codespace at
[github.com/codespaces](https://github.com/codespaces) when you are done: it uses your free hours until then.
PAGE
)
mv "$page.new" "$page"
say "The address and the password are in $page"
if $prepare_only; then exit 0; fi

# The Docker of a codespace starts at the same time as this script.
for _ in $(seq 60); do
  if docker info >/dev/null 2>&1; then break; fi
  sleep 1
done
scripts/start.sh
say "In this codespace the app is at $app"
