#!/usr/bin/env bash
# Runs OpenBB (Apache-2.0 from version 5 on, github.com/OpenBB-finance/OpenBB) next to the app, never
# inside it. It lives in .openbb/, which git ignores, and answers this computer only.
#
#   scripts/openbb.sh          install the pinned version, fill in .env and run it until Ctrl+C
#   scripts/openbb.sh check    say which licences the installed packages have

source "$(dirname "${BASH_SOURCE[0]}")/lib/common.sh"

HOME_DIR="$ROOT/.openbb"
PYTHON="$HOME_DIR/venv/bin/python"
PORT=6900

install() {
  need uv "See https://docs.astral.sh/uv/."
  [ -x "$PYTHON" ] || uv venv --quiet --python 3.13 "$HOME_DIR/venv"
  uv pip install --quiet --python "$PYTHON" -r "$ROOT/infra/openbb/requirements.txt"
}

# Fails when a package under the GPL or the AGPL came along.
check() {
  "$PYTHON" -I - <<'PY'
import importlib.metadata as packages
import sys

banned = []
for package in packages.distributions():
    told = [package.metadata.get("License-Expression") or package.metadata.get("License") or ""]
    told += [c for c in package.metadata.get_all("Classifier") or [] if c.startswith("License")]
    if any("GPL" in words[:200] and "LGPL" not in words[:200] for words in told):
        banned.append(f"{package.metadata['Name']} {package.version}")
if banned:
    sys.exit("These packages are GPL or AGPL: " + ", ".join(banned))
print("No package is GPL or AGPL.")
PY
}

case "${1:-start}" in
  start)
    install
    check
    scripts/setup.sh --env-only
    env_fill "$ROOT/.env" OPENBB_URL "http://127.0.0.1:$PORT"
    env_fill "$ROOT/.env" OPENBB_USERNAME harness
    env_fill "$ROOT/.env" OPENBB_PASSWORD "$(random_secret)"
    [ -n "$(setting FRED_API_KEY "")" ] || \
      say "FRED_API_KEY is empty in .env. OpenBB starts, but has no data."
    say "Turn it on in the app: Admin > Integrations > OpenBB macro data. Restart the app first."
    # Its own home folder, so it reads no settings of another OpenBB on this computer.
    HOME="$HOME_DIR" OPENBB_API_AUTH=true \
      OPENBB_API_USERNAME="$(setting OPENBB_USERNAME "")" \
      OPENBB_API_PASSWORD="$(setting OPENBB_PASSWORD "")" \
      FRED_API_KEY="$(setting FRED_API_KEY "")" \
      exec "$HOME_DIR/venv/bin/openbb-api" --host 127.0.0.1 --port "$PORT" --no-build
    ;;
  check) check ;;
  -h | --help) usage ;;
  *) die "Unknown command $1. See --help." ;;
esac
