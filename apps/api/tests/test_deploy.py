"""``deploy.sh`` between a release that keeps finished orders in rows and one that is older.

Docker and curl are stand-ins, so this needs neither. ``infra/deploy/test.sh`` uses the real ones.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[3]
OLD, NEW = (f"localhost:1/api@sha256:{digit * 64}" for digit in "12")
WEB = f"localhost:1/web@sha256:{'3' * 64}"

# Accounts are "split" once the new image has run, and the old one is ready only with "whole" ones.
DOCKER = r"""#!/bin/bash
case "$*" in
  *find_spec*) [[ "$*" == *"$NEW"* ]]; exit ;;
  *is_market_open*) echo closed ;;
  *"document --join"*)
    [ "$API_IMAGE" = "$NEW" ] || exit 1
    [ "$(cat "$WORK/stopped")" = "api core worker " ] || exit 1
    echo join >>"$WORK/log"
    [ ! -e "$WORK/lost" ] || exit 1
    echo whole >"$WORK/accounts" ;;
  "compose --profile * stop "*) printf '%s ' "${@: -1}" >>"$WORK/stopped" ;;
  "compose up"*--wait-timeout*)
    echo "$API_IMAGE" >"$WORK/running"
    echo "up $API_IMAGE" >>"$WORK/log"
    : >"$WORK/stopped"
    [ "$API_IMAGE" != "$NEW" ] || echo split >"$WORK/accounts" ;;
  "compose --profile * ps"*) echo "${@: -1}" ;;
  "inspect "*) if [ "${@: -1}" = web ]; then echo "$WEB"; else cat "$WORK/running"; fi ;;
esac
"""
CURL = r"""#!/bin/bash
case "$*" in
  *kill-switch*) cat >/dev/null ;;
  *readyz*)
    if [ "$(cat "$WORK/running")" = "$OLD" ] && [ "$(cat "$WORK/accounts")" = split ]; then
      echo '{"status": "unavailable"}'
    else
      echo '{"status": "ok"}'
    fi ;;
esac
"""
CHECK = '#!/bin/bash\n[ ! -e "$WORK/broken" ] || [ "$(cat "$WORK/running")" != "$NEW" ]\n'


class Server:
    def __init__(self, folder: Path) -> None:
        self.folder, self.state = folder, folder / "state"
        for name in ("infra/deploy", "infra/postgres", "scripts/lib"):
            shutil.copytree(ROOT / name, folder / name)
        for name, text in {
            "bin/docker": DOCKER,
            "bin/curl": CURL,
            "scripts/check.sh": CHECK,
            "scripts/setup.sh": "#!/bin/bash\n",
        }.items():
            path = folder / name
            path.parent.mkdir(exist_ok=True)
            path.write_text(text)
            path.chmod(0o755)
        (folder / ".env").write_text("HARNESS_API_TOKEN=\n")
        (folder / "accounts").write_text("whole\n")
        for name, image in (("old", OLD), ("new", NEW)):
            text = f"COMMIT={name}\nAPI_IMAGE={image}\nWEB_IMAGE={WEB}\n"
            (folder / f"{name}.env").write_text(text)

    def run(self, script: str, *arguments: str) -> subprocess.CompletedProcess[str]:
        env = os.environ | {
            "PATH": f"{self.folder / 'bin'}:{os.environ['PATH']}",
            "DEPLOY_STATE_DIR": str(self.state),
            "WORK": str(self.folder),
            "OLD": OLD,
            "NEW": NEW,
            "WEB": WEB,
        }
        return subprocess.run(  # noqa: S603 - our own script
            [self.folder / "infra/deploy" / script, *arguments],
            cwd=self.folder,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def deploy(self, name: str) -> subprocess.CompletedProcess[str]:
        return self.run("deploy.sh", str(self.folder / f"{name}.env"))

    def read(self, name: str) -> str:
        return (self.folder / name).read_text().strip()


@pytest.fixture
def server(tmp_path: Path) -> Server:
    server = Server(tmp_path)
    first = server.deploy("old")
    assert first.returncode == 0, first.stderr
    assert "join" not in server.read("log")  # nothing knows the new way yet
    return server


def test_a_failed_release_goes_back_with_accounts_that_the_older_one_reads(server: Server) -> None:
    (server.folder / "broken").touch()
    done = server.deploy("new")
    assert done.returncode == 1 and "The last good one is running again" in done.stderr
    assert server.read("log").splitlines() == [f"up {OLD}", f"up {NEW}", "join", f"up {OLD}"]


def test_going_back_later_does_the_same(server: Server) -> None:
    assert server.deploy("new").returncode == 0
    assert "join" not in server.read("log")
    done = server.run("rollback.sh")
    assert done.returncode == 0, done.stderr
    assert server.read("log").splitlines()[-2:] == ["join", f"up {OLD}"]
    assert server.read("accounts") == "whole"


def test_an_account_that_cannot_go_back_keeps_the_newer_release(server: Server) -> None:
    assert server.deploy("new").returncode == 0
    (server.folder / "lost").touch()
    done = server.run("rollback.sh")
    assert done.returncode == 1 and "The last good one is running again" in done.stderr
    assert server.read("running") == NEW
