"""Runs one backtest in a process of its own, so that it can be stopped at any moment.

The process sends how far it is after each session, at most a few times a second. A cancel, the time
limit or a stop of the worker kills it. When the worker itself dies, the process ends at its next
message, and another worker starts the run again from its first session.
"""

from __future__ import annotations

import asyncio
import multiprocessing
import os
import resource
import signal
import time
import traceback
from contextlib import suppress
from multiprocessing.connection import Connection
from typing import Any

import structlog
from harness.research import BacktestSpec
from harness.tools import ToolError
from harness_backtest import run_spec
from sqlalchemy.exc import SQLAlchemyError

from harness_api.backtest_runs import run_id_of
from harness_api.backtests import ProviderFactory
from harness_api.store import BacktestStore
from harness_api.worker.runner import Failed, Run, in_thread

log = structlog.get_logger("harness_api.worker.backtest")

_EVERY_SECONDS = 0.25


class BacktestStopped(Exception):
    """The process ended without an answer. Another try may work."""


class BacktestJob:
    def __init__(
        self,
        store: BacktestStore,
        factory: ProviderFactory,
        *,
        seconds: float,
        memory_mb: int,
    ) -> None:
        self._store = store
        self._factory = factory
        self._seconds = seconds
        self._memory_mb = memory_mb

    async def __call__(self, run: Run) -> None:
        run_id = run_id_of(run.key)
        if await self._store.exists(run_id):  # the worker before this one died just after saving
            return
        try:
            async with asyncio.timeout(self._seconds) as limit:
                report = await self._in_a_process(run)
        except TimeoutError:
            if not limit.expired():
                raise
            raise Failed(f"The backtest took longer than {self._seconds:g} seconds.") from None
        await self._store.save(report, run_id, owner=run.payload["owner"])

    async def _in_a_process(self, run: Run) -> dict[str, Any]:
        # forkserver: a plain fork copies our threads' locks.
        context = multiprocessing.get_context("forkserver")
        incoming, outgoing = context.Pipe(duplex=False)
        process = context.Process(
            target=_work,
            args=(outgoing, self._factory, run.payload, self._memory_mb),
            daemon=True,
        )
        try:
            await in_thread(process.start)
            outgoing.close()  # so that the pipe ends when the process does
            while True:
                kind, value = await _next(incoming)
                if kind == "report":
                    return dict(value)
                if kind == "refused":
                    raise Failed(value)
                if kind == "error":
                    log.error("backtest_failed", key=run.key, trace=value)
                    raise BacktestStopped("The backtest failed because of a problem on our side.")
                with suppress(SQLAlchemyError):  # a missed step of progress is no reason to stop
                    await run.save(value)
        except EOFError:
            raise BacktestStopped("The backtest's process ended before it was done.") from None
        finally:
            incoming.close()
            outgoing.close()
            if process.pid is not None:
                process.kill()
                await in_thread(process.join)


async def _next(incoming: Connection) -> tuple[str, Any]:
    """Wait for a message without holding a thread."""
    loop, ready = asyncio.get_running_loop(), asyncio.Event()
    loop.add_reader(incoming.fileno(), ready.set)
    try:
        await ready.wait()
    finally:
        loop.remove_reader(incoming.fileno())
    message: tuple[str, Any] = incoming.recv()
    return message


# --- inside the process -----------------------------------------------------------------------


def _work(
    outgoing: Connection, factory: ProviderFactory, payload: dict[str, Any], memory_mb: int
) -> None:
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl-C is for the worker, which stops us
    os.nice(10)
    before = limit_memory(memory_mb)
    sent_at = 0.0

    def tell(done: int, total: int) -> None:
        nonlocal sent_at
        now = time.monotonic()
        if done == total or now - sent_at >= _EVERY_SECONDS:
            sent_at = now
            outgoing.send(("progress", {"done": done, "total": total}))

    try:
        try:
            tell(0, payload["sessions"])
            spec = BacktestSpec.model_validate(payload["spec"])
            report = run_spec(factory(), spec, payload["version"], on_session=tell)
            answer: tuple[str, Any] = ("report", report.model_dump(mode="json"))
        finally:
            # At the limit there is no room to send even the reason. Without an answer the worker
            # takes this for a crash, and tries again a run that can't work.
            _set_memory_limit(before)
    except BrokenPipeError:  # the worker is gone, so nobody waits for this
        return
    except ToolError as error:
        answer = ("refused", str(error))
    except MemoryError:
        answer = ("refused", f"The backtest needed more than {memory_mb} MB of memory.")
    except Exception:
        answer = ("error", traceback.format_exc())
    with suppress(BrokenPipeError):
        outgoing.send(answer)


def limit_memory(megabytes: int) -> tuple[int, int]:
    """Gives the limits from before. Only the soft one changes, so that it can be lifted again."""
    before = resource.getrlimit(resource.RLIMIT_DATA)
    _set_memory_limit((megabytes * 1024 * 1024, before[1]))
    return before


def _set_memory_limit(limits: tuple[int, int]) -> None:
    # Not every system enforces it. Linux does.
    with suppress(OSError, ValueError):
        resource.setrlimit(resource.RLIMIT_DATA, limits)
