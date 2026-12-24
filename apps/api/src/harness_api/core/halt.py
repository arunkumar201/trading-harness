"""The kill switch that needs only ``core``: a Unix socket, and a file for when it doesn't answer.

Both can only stop trading. The socket takes a reason and nothing else, so it has no way to ask for
a start, and any call to it halts. The file means halted while it exists, whatever it holds.

``python -m harness_api.core.halt "reason"`` is the client that ``scripts/halt.sh`` runs. This file
imports only the standard library, so that the client starts fast and has little that can break.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import socket
import stat
import sys
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

ANSWER_SECONDS = 2.0
_REASON_SECONDS = 0.5
_REASON_BYTES = 2000
_REASON_LENGTH = 500
_HALTED = b"halted\n"

# What the audit log says after "system:".
BY_COMMAND = "halt.sh"
BY_FILE = "halt-file"
BY_SERVER = (f"system:{BY_COMMAND}", f"system:{BY_FILE}")


def clean(text: str, default: str) -> str:
    """``text`` as one short line. PostgreSQL refuses some characters, and a halt must be saved."""
    line = "".join(c if c.isprintable() else " " for c in text)
    return " ".join(line.split())[:_REASON_LENGTH].rstrip() or default


class Halt:
    """The halt path inside ``core``. ``stop`` halts the account and saves it."""

    def __init__(
        self,
        folder: Path,
        stop: Callable[[str, str], Awaitable[None]],
        halted: Callable[[], Awaitable[bool]],
    ) -> None:
        self._folder = folder
        self._file = folder / "HALT"
        self._stop = stop
        self._halted = halted
        self._halting = 0

    def engaged(self) -> bool:
        """Whether trading may not be started: the file is there, or a halt is being saved."""
        return self._halting > 0 or self.file_exists()

    def file_exists(self) -> bool:
        """Anything by that name counts, a broken link too. When we can't tell, it is there."""
        try:
            self._file.lstat()
        except FileNotFoundError:
            return False
        except OSError:
            return True
        return True

    async def check(self) -> None:
        """Halt if the file is there and trading isn't stopped yet."""
        if self.file_exists() and not await self._halted():
            await self._halt(BY_FILE, self._read())

    @contextlib.asynccontextmanager
    async def listen(self) -> AsyncIterator[None]:
        """Take calls on the socket. Only the process that holds the lease may do this."""
        self._folder.mkdir(parents=True, exist_ok=True)
        # Replaces the socket that a killed process left behind.
        server = await asyncio.start_unix_server(self._answer, self._folder / "core.sock")
        try:
            yield
        finally:
            server.close()

    async def _answer(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        given = b""
        try:
            # A caller that sends nothing, or too slowly, still halts.
            with contextlib.suppress(TimeoutError, OSError):
                async with asyncio.timeout(_REASON_SECONDS):
                    while len(given) < _REASON_BYTES and (part := await reader.read(_REASON_BYTES)):
                        given += part
            await self._halt(
                BY_COMMAND, clean(given.decode(errors="replace"), "Stopped by a command.")
            )
            with contextlib.suppress(OSError):  # the caller may be gone, but the halt is saved
                writer.write(_HALTED)
                await writer.drain()
        finally:
            writer.close()

    async def _halt(self, by: str, reason: str) -> None:
        self._halting += 1
        try:
            await self._stop(by, reason)
        finally:
            self._halting -= 1

    def _read(self) -> str:
        """The reason in the file, if it has a readable one."""
        found = b""
        with contextlib.suppress(OSError):
            # Not blocking, because the file may be a pipe that nobody writes to.
            number = os.open(self._file, os.O_RDONLY | os.O_NONBLOCK)
            try:
                if stat.S_ISREG(os.fstat(number).st_mode):
                    found = os.read(number, _REASON_BYTES)
            finally:
                os.close(number)
        return clean(found.decode(errors="replace"), "The halt file is there.")


def ask(folder: Path, reason: str, seconds: float = ANSWER_SECONDS) -> bool:
    """Tell ``core`` to halt. True once it says that the halt is saved for every account."""
    deadline = time.monotonic() + seconds
    try:
        with socket.socket(socket.AF_UNIX) as core:
            core.settimeout(seconds)
            core.connect(str(folder / "core.sock"))
            core.sendall(reason.encode())
            core.shutdown(socket.SHUT_WR)
            core.settimeout(max(deadline - time.monotonic(), 0.001))
            return core.recv(len(_HALTED)) == _HALTED
    except OSError:
        return False


def write_file(folder: Path, reason: str) -> None:
    """Leave the halt file. Raises ``OSError`` only when there is none afterwards."""
    file = folder / "HALT"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        file.write_text(reason + "\n")
    except OSError:
        if not os.path.lexists(file):
            raise


def main(arguments: list[str]) -> int:
    """0: every account has halted. 3: core didn't confirm it, so the file is there. 1: neither."""
    folder = Path(os.environ.get("CORE_RUN_DIR") or "data/run")
    reason = clean(" ".join(arguments), "Stopped by a command.")
    if ask(folder, reason):
        print("Halted. Working orders are cancelled.")
        return 0
    try:
        write_file(folder, reason)
    except OSError as error:
        print(f"NOT HALTED: core doesn't answer, and {folder}/HALT: {error}", file=sys.stderr)
        return 1
    print(
        f"core didn't confirm that every account stopped, so {folder}/HALT is there now. If core"
        " runs, it halts within about a second. If not, it halts when it starts.",
        file=sys.stderr,
    )
    return 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
