"""A ZIP file of JSON lists, written row by row, so that a long history doesn't fill the memory."""

from __future__ import annotations

import asyncio
import zipfile
from collections.abc import AsyncGenerator, AsyncIterable, Mapping
from contextlib import suppress
from datetime import datetime
from tempfile import SpooledTemporaryFile
from typing import Any

import orjson
from harness.calendar import IST
from starlette.responses import StreamingResponse

_IN_MEMORY = 8 * 1024 * 1024
_PIECE = 256 * 1024
_ROWS = 200


class Archive:
    def __init__(self) -> None:
        self._file = SpooledTemporaryFile(max_size=_IN_MEMORY)  # noqa: SIM115 - see close
        self._zip = zipfile.ZipFile(self._file, "w", zipfile.ZIP_DEFLATED)

    def close(self) -> None:
        with suppress(OSError, ValueError):
            self._zip.close()
        self._file.close()

    async def text(self, name: str, text: str) -> None:
        await asyncio.to_thread(self._zip.writestr, name, text)

    async def file(self, name: str, data: bytes) -> None:
        await asyncio.to_thread(self._zip.writestr, name, data)

    async def one(self, name: str, value: Mapping[str, Any]) -> None:
        await self.text(name, _dumps(value, orjson.OPT_INDENT_2).decode())

    async def rows(self, name: str, rows: AsyncIterable[Mapping[str, Any]]) -> int:
        """One JSON list with a row on each line. Returns how many there were."""
        count = 0
        with self._zip.open(name, "w", force_zip64=True) as entry:
            waiting: list[bytes] = [b"[\n"]
            async for row in rows:
                waiting.append((b",\n" if count else b"") + _dumps(row))
                count += 1
                if len(waiting) >= _ROWS:
                    await asyncio.to_thread(entry.write, b"".join(waiting))
                    waiting.clear()
            waiting.append(b"\n]\n")
            await asyncio.to_thread(entry.write, b"".join(waiting))
        return count

    def response(self, name: str, now: datetime) -> StreamingResponse:
        """Sends the file and then throws it away."""
        self._zip.close()
        size = self._file.tell()
        self._file.seek(0)

        async def pieces() -> AsyncGenerator[bytes]:
            try:
                while piece := await asyncio.to_thread(self._file.read, _PIECE):
                    yield piece
            finally:
                self.close()

        day = now.astimezone(IST).date()
        return StreamingResponse(
            pieces(),
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="{name}-{day}.zip"',
                "X-Export-Bytes": str(size),
            },
        )


def _dumps(value: Any, option: int = 0) -> bytes:
    return orjson.dumps(value, default=str, option=option)  # str: amounts stay exact
