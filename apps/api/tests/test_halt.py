"""The kill switch that needs only ``core``. The tests marked integration need PostgreSQL."""

from __future__ import annotations

import asyncio
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from api_support import until
from harness.paper import OrderTicket
from harness_api.context import FIRST_ORGANISATION, Caller, Role, set_caller
from harness_api.core.commands import (
    CommandLoop,
    CoreClient,
    PlaceOrder,
    Request,
    Sender,
    SetTradingState,
)
from harness_api.core.halt import Halt, ask, clean, main
from harness_api.core.service import Core as CoreService
from harness_api.db import create_engine
from harness_api.http import ApiError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

SECRET = "test-only-" + "x" * 32
PERSON = Caller("session", role=Role.ADMIN, session="abc", fresh=True)
ROOT = Path(__file__).parents[3]


class Account:
    """What ``core`` halts, without the database."""

    def __init__(self, folder: Path) -> None:
        self.stops: list[tuple[str, str]] = []
        self.halt = Halt(folder, self.stop, self.halted)

    async def stop(self, by: str, reason: str) -> None:
        assert self.halt.engaged()  # nothing may start trading while a halt is saved
        self.stops.append((by, reason))

    async def halted(self) -> bool:
        return bool(self.stops)


def _broken_link(file: Path) -> None:
    file.symlink_to("nowhere")


WAYS: dict[str, tuple[Callable[[Path], object], str]] = {
    "text": (lambda f: f.write_text("too risky\n"), "too risky"),
    "empty": (lambda f: f.touch(), "The halt file is there."),
    "binary": (lambda f: f.write_bytes(b"\x00\xff\xfe\x00"), "\ufffd\ufffd"),
    "no rights": (lambda f: (f.touch(), f.chmod(0)), "The halt file is there."),
    "folder": (lambda f: f.mkdir(), "The halt file is there."),
    "broken link": (_broken_link, "The halt file is there."),
    "pipe": (os.mkfifo, "The halt file is there."),
    "huge": (lambda f: f.write_text("no " * 100_000), ("no " * 167)[:500].strip()),
}


@pytest.mark.parametrize("way", WAYS)
async def test_a_halt_file_halts_whatever_it_is(tmp_path: Path, way: str) -> None:
    account = Account(tmp_path)
    await account.halt.check()
    assert (account.stops, account.halt.engaged()) == ([], False)
    make, reason = WAYS[way]
    make(tmp_path / "HALT")
    await asyncio.wait_for(account.halt.check(), 1)
    await account.halt.check()  # already halted: not a second time
    assert account.stops == [("halt-file", reason)]
    assert account.halt.engaged()


async def test_a_halt_file_that_cannot_be_looked_at_counts_as_there(tmp_path: Path) -> None:
    (tmp_path / "file").touch()
    assert Account(tmp_path / "file").halt.file_exists()  # NotADirectoryError


async def test_any_call_to_the_socket_halts(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.chdir(tmp_path)  # a short path: a socket's may have about 100 characters
    folder = Path("run")
    account = Account(folder)
    async with account.halt.listen():
        assert await asyncio.to_thread(ask, folder, "drill")
        assert await asyncio.to_thread(ask, folder, "")
        with socket.socket(socket.AF_UNIX) as silent:  # never says anything, and never hangs up
            silent.connect(str(folder / "core.sock"))
            await until(lambda: _is(len(account.stops) == 3))
    assert [reason for _, reason in account.stops] == ["drill", *["Stopped by a command."] * 2]
    assert not ask(folder, "after the end")


async def _is(value: bool) -> bool:
    return value


def test_a_reason_is_always_one_line_that_can_be_saved() -> None:
    assert clean(" a\n\x00\x1b[31m b\ud800 ", "x") == "a [31m b"
    assert clean("\n", "nothing") == "nothing"


def test_no_answer_leaves_the_file(
    tmp_path: Path, monkeypatch: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["market", "is wild"]) == 3
    assert Path("data/run/HALT").read_text() == "market is wild\n"

    Path("silent").mkdir()
    monkeypatch.setenv("CORE_RUN_DIR", "silent")
    with socket.socket(socket.AF_UNIX) as stuck:
        stuck.bind("silent/core.sock")
        stuck.listen()
        began = time.monotonic()
        assert main([]) == 3
    assert 1.9 < time.monotonic() - began < 3
    assert Path("silent/HALT").exists()

    Path("file").touch()
    monkeypatch.setenv("CORE_RUN_DIR", "file")
    assert main([]) == 1
    assert "NOT HALTED" in capsys.readouterr().err


async def test_a_waiting_command_cannot_undo_a_halt() -> None:
    ran = []

    async def handle(given: Request) -> None:
        ran.append(given)
        loop.refuse_waiting(ApiError(409, "conflict", "stopped"))  # a halt while this one runs

    def ask_for(state: Any) -> Request:
        command = SetTradingState(state=state, reason="x")
        return Request(command=command, sender=Sender(kind="session", fresh=True))

    loop = CommandLoop(handle, lambda: True)
    first = asyncio.create_task(loop.submit(ask_for("REDUCING")))
    second = asyncio.create_task(loop.submit(ask_for("ACTIVE")))
    await asyncio.sleep(0)
    worker = asyncio.create_task(loop.run())
    await first
    with pytest.raises(ApiError, match="stopped"):
        await second
    assert len(ran) == 1
    loop.stop()
    await worker


class Paper:
    """The paper account as ``core`` calls it, without the database."""

    account_id, organisation_id, sessions = "test", FIRST_ORGANISATION, None

    def __init__(self) -> None:
        self.state = "ACTIVE"
        self.placed_while: list[str] = []

    async def look(self) -> tuple[str, None, None]:
        return self.state, None, None

    async def set_trading_state(self, state: str, reason: str) -> None:
        self.state = state

    async def placed(self, key: str | None) -> None:
        """No order was placed before."""

    async def place(self, ticket: OrderTicket) -> None:
        self.placed_while.append(self.state)


class HeldLease:
    account_id, fence = "test", None

    def holds(self) -> bool:
        return True


async def test_core_looks_for_the_file_before_each_command_and_refuses_the_waiting_ones(
    tmp_path: Path,
) -> None:
    paper, person = Paper(), Sender(kind="session", fresh=True)
    core: Any = CoreService(paper, HeldLease(), tmp_path)  # type: ignore[arg-type]  # stand-ins
    core.limits_version = 1  # ready for commands
    order = PlaceOrder(ticket=OrderTicket(symbol="ZELQORA", side="BUY", quantity=1))
    start = SetTradingState(state="ACTIVE", reason="go on")
    first = asyncio.create_task(core.commands.submit(Request(command=order, sender=person)))
    second = asyncio.create_task(core.commands.submit(Request(command=start, sender=person)))
    await asyncio.sleep(0)
    (tmp_path / "HALT").touch()  # nothing has looked for it yet

    worker = asyncio.create_task(core.commands.run())
    await first
    assert paper.placed_while == ["HALTED"]  # so the account refuses the order
    with pytest.raises(ApiError, match="Trading was stopped first"):
        await second
    assert paper.state == "HALTED"
    core.commands.stop()
    await worker


# --- halt.sh ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("codes", "expected", "calls"),
    [
        ({"exec": 0}, 0, ["exec"]),
        ({"exec": 3}, 3, ["exec"]),  # core is stuck, and the file is there
        ({"exec": 1, "run": 3}, 3, ["exec", "run"]),  # core isn't running
        ({"exec": 1, "run": 1}, 1, ["exec", "run"]),
    ],
)
def test_the_script_says_whether_docker_s_core_halted(
    tmp_path: Path, codes: dict[str, int], expected: int, calls: list[str]
) -> None:
    fake = tmp_path / "docker"  # so that the test can't touch a real app on this computer
    cases = "".join(f"{name}) exit {code} ;; " for name, code in codes.items())
    fake.write_text(f'#!/bin/sh\necho "$*" >>"{tmp_path}/calls"\ncase "$2" in {cases}esac\n')
    fake.chmod(0o755)
    done = subprocess.run(  # noqa: S603 - our own script
        [shutil.which("bash") or "bash", str(ROOT / "scripts/halt.sh"), "two words"],
        env={"PATH": f"{tmp_path}:{os.environ['PATH']}", "CORE_RUN_DIR": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert done.returncode == expected, done.stderr
    lines = (tmp_path / "calls").read_text().splitlines()
    assert [line.split()[1] for line in lines if " ps " not in line] == calls
    assert all(line.endswith("harness_api.core.halt two words") for line in lines)


# --- the drill ----------------------------------------------------------------------------------


@pytest.fixture
async def engine(postgres_server: str) -> AsyncIterator[AsyncEngine]:
    engine = create_engine(postgres_server)
    async with engine.begin() as connection:
        await connection.execute(text("DROP SCHEMA public CASCADE"))
        await connection.execute(text("CREATE SCHEMA public"))
    yield engine
    await engine.dispose()


class Core:
    """A real core process. No API and no Redis run beside it."""

    def __init__(self, database_url: str, folder: Path) -> None:
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        self.folder, self.log = folder, folder / "core.log"
        self._env = {
            "DATABASE_URL": database_url,
            "CORE_SECRET": SECRET,
            "CORE_PORT": str(port),
            "CORE_LEASE_SECONDS": "3",
        }
        self.client = CoreClient(self.url, SECRET)
        self.start()

    def start(self) -> None:
        with self.log.open("ab") as out:
            self.process = subprocess.Popen(  # noqa: S603 - our own file
                [sys.executable, str(Path(__file__).with_name("sample_core.py"))],
                env=os.environ | self._env,
                cwd=self.folder,
                stdout=out,
                stderr=subprocess.STDOUT,
            )

    async def up(self) -> None:
        async def ready() -> bool:
            assert self.process.poll() is None, self.log.read_text()
            try:
                async with httpx.AsyncClient() as http:
                    return (await http.get(self.url + "/readyz")).status_code == 200
            except httpx.TransportError:
                return False

        await until(ready, 60)

    async def place(self, key: str) -> Any:
        ticket = OrderTicket(symbol="ZELQORA", side="BUY", quantity=1)
        return await self.client.send(PlaceOrder(ticket=ticket), key)

    async def activate(self) -> Any:
        return await self.client.send(SetTradingState(state="ACTIVE", reason="checked"))

    def halt(self, reason: str) -> int:
        return subprocess.run(  # noqa: S603 - our own module
            [sys.executable, "-m", "harness_api.core.halt", reason], cwd=self.folder, timeout=30
        ).returncode


@pytest.fixture
def core(postgres_server: str, tmp_path: Path, engine: AsyncEngine) -> Iterator[Core]:
    core = Core(postgres_server, tmp_path)
    yield core
    core.process.kill()  # also ends a paused one
    core.process.wait(10)


async def rows(engine: AsyncEngine, query: str) -> list[tuple[Any, ...]]:
    async with engine.connect() as connection:
        return [tuple(row) for row in await connection.execute(text(query))]


async def halted(engine: AsyncEngine) -> bool:
    """The state is saved as HALTED, and no order waits any more."""
    state = "SELECT state->'trading_state'->>'state' FROM paper_accounts"
    orders = "SELECT DISTINCT status FROM paper_orders"
    return await rows(engine, state) == [("HALTED",)] and await rows(engine, orders) == [
        ("CANCELLED",)
    ]


HALTS = "SELECT actor, reason FROM audit_log WHERE action = 'trading.halted' ORDER BY seq"


@pytest.mark.integration
async def test_the_command_halts_core_without_api_and_redis(
    core: Core, engine: AsyncEngine
) -> None:
    set_caller(PERSON)
    await core.up()
    assert (await core.place("one"))["status"] == "OPEN"
    assert not await halted(engine)

    began = time.monotonic()
    assert await asyncio.to_thread(core.halt, "drill") == 0
    assert time.monotonic() - began < 2
    assert await halted(engine)
    assert await rows(engine, HALTS) == [("system:halt.sh", "drill")]
    assert (await core.place("two"))["reason_code"] == "TRADING_HALTED"

    # A crash and a new start: still halted. Only a person starts trading again.
    core.process.kill()
    core.process.wait(10)
    core.start()
    await core.up()
    assert (await core.place("three"))["reason_code"] == "TRADING_HALTED"
    assert (await core.activate())["trading_state"] == "ACTIVE"
    assert (await core.place("four"))["status"] == "OPEN"
    await core.client.close()


@pytest.mark.integration
async def test_the_halt_file_halts_an_idle_a_stuck_and_a_stopped_core(
    core: Core, engine: AsyncEngine
) -> None:
    set_caller(PERSON)
    await core.up()
    file = core.folder / "data/run/HALT"

    # Idle: no order arrives, and the file holds nonsense.
    await core.place("one")
    file.write_bytes(b"\x00\xff")
    await until(lambda: halted(engine), 2)

    # While the file is there, nobody can start trading. Without it, trading is still stopped.
    with pytest.raises(ApiError) as refused:
        await core.activate()
    assert refused.value.status == 409
    file.unlink()
    await asyncio.sleep(1.5)
    assert await halted(engine)
    await core.activate()

    # Stuck: the command gets no answer, and the file halts core once it goes on.
    await core.place("two")
    os.kill(core.process.pid, signal.SIGSTOP)
    assert await asyncio.to_thread(core.halt, "stuck") == 3
    os.kill(core.process.pid, signal.SIGCONT)
    await until(lambda: halted(engine), 5)
    file.unlink()
    await core.activate()

    # Stopped: the next start finds the file, and takes its first order after the halt.
    await core.place("three")
    core.process.terminate()
    assert await asyncio.to_thread(core.process.wait, 30) == 0
    assert core.halt("stopped") == 3
    assert not await halted(engine)
    core.start()
    await core.up()
    assert await halted(engine)
    assert (await core.place("four"))["reason_code"] == "TRADING_HALTED"
    reasons = [reason for _, reason in await rows(engine, HALTS)]
    assert reasons == ["\ufffd", "stuck", "stopped"]
    await core.client.close()
