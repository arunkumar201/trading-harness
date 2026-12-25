#!/usr/bin/env bash
# Checks that a codespace starts the app, that the API will know its address, and that the password is
# printed nowhere. Runs copies of the scripts with stand-ins for Docker and start.sh, so it starts nothing.

source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

mkdir -p "$tmp/repo/scripts/lib" "$tmp/bin"
cp scripts/codespaces.sh scripts/setup.sh "$tmp/repo/scripts/"
cp scripts/lib/common.sh "$tmp/repo/scripts/lib/"
cp .env.example "$tmp/repo/"
# shellcheck disable=SC2016 # the stand-in expands $0, not this script
printf '#!/bin/sh\ntouch "$(dirname "$0")/../started"\n' >"$tmp/repo/scripts/start.sh"
printf '#!/bin/sh\nexit 0\n' >"$tmp/bin/docker"
chmod +x "$tmp/repo/scripts/start.sh" "$tmp/bin/docker"

# codespace NAME [OPTION]: what GitHub does on a start of the codespace NAME.
codespace() {
  local name=$1
  shift
  (
    unset WEB_PORT HARNESS_PASSWORD
    PATH="$tmp/bin:$PATH" CODESPACES=true CODESPACE_NAME="$name" \
      GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN=app.github.dev \
      "$tmp/repo/scripts/codespaces.sh" "$@" >>"$tmp/log" 2>&1
  ) || die "scripts/codespaces.sh failed: $(cat "$tmp/log")"
}

# knows NAME: the API accepts the address of the codespace NAME and this computer's, and no other.
knows() {
  local want="http://localhost:3100,https://localhost:3100,http://127.0.0.1:3100,https://$1-3100.app.github.dev"
  [ "$(grep '^CORS_ORIGINS=' "$tmp/repo/.env")" = "CORS_ORIGINS=$want" ] ||
    die "CORS_ORIGINS in .env is not $want"
  grep -qF "(https://$1-3100.app.github.dev)" "$tmp/repo/data/open-the-app.md" ||
    die "open-the-app.md does not link to the codespace $1"
}

(unset CODESPACES && "$tmp/repo/scripts/codespaces.sh" >/dev/null)
[ ! -e "$tmp/repo/.env" ] || die "scripts/codespaces.sh did something outside a codespace"

codespace first --prepare
knows first
grep -qx "MARKET_PROVIDER=synthetic" "$tmp/repo/.env" || die "A new codespace does not start on made-up prices"
env_set "$tmp/repo/.env" MARKET_PROVIDER bhavcopy
[ ! -e "$tmp/repo/started" ] || die "scripts/codespaces.sh --prepare started the app"

echo GEMINI_API_KEY=mine >>"$tmp/repo/.env"
password="$(env_get "$tmp/repo/.env" HARNESS_PASSWORD)"
codespace second
knows second
[ -e "$tmp/repo/started" ] || die "scripts/codespaces.sh did not start the app"
grep -qx "GEMINI_API_KEY=mine" "$tmp/repo/.env" || die "scripts/codespaces.sh lost a value in .env"
grep -qx "MARKET_PROVIDER=bhavcopy" "$tmp/repo/.env" || die "A later start changed MARKET_PROVIDER"
[ -n "$password" ] || die "scripts/codespaces.sh made no password"
grep -qx "$password" "$tmp/repo/data/open-the-app.md" ||
  die "The password in open-the-app.md is not the one in .env"
if grep -qF "$password" "$tmp/log"; then die "scripts/codespaces.sh printed the password"; fi
for file in data/open-the-app.md .env; do
  git check-ignore --quiet "$file" || die "Git does not ignore $file, which has the password"
done

node - .devcontainer/devcontainer.json <<'JS' || die ".devcontainer/devcontainer.json does not start the app in a codespace"
const text = require("node:fs").readFileSync(process.argv[2], "utf8");
const config = JSON.parse(text.replace(/^\s*\/\/.*$/gm, ""));
require("node:assert").deepStrictEqual(
  {
    start: config.postStartCommand,
    prepares: config.onCreateCommand.endsWith("&& scripts/codespaces.sh --prepare"),
    docker: Object.keys(config.features).some((name) => name.includes("/docker-in-docker:")),
    ports: config.forwardPorts,
    others: config.otherPortsAttributes.onAutoForward,
    opens: config.customizations.codespaces.openFiles,
  },
  {
    start: "scripts/codespaces.sh",
    prepares: true,
    docker: true,
    ports: [3100],
    others: "ignore",
    opens: ["data/open-the-app.md"],
  },
);
JS
say "A codespace starts the app, and the API knows its address"
