"""Quick research runs in other processes, so it can't slow a request down.

Whole backtests run in the worker instead: see ``harness_api.backtest_runs``.

Each worker is a pool of one process. A run that takes too long, or a worker that dies, then costs
only that worker: it is stopped and a fresh one takes its place.
"""

from __future__ import annotations

import asyncio
import multiprocessing
import os
import signal
from collections.abc import Awaitable, Callable, Iterable
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from contextlib import AbstractAsyncContextManager, nullcontext, suppress
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

import structlog
from harness.connectors import ResearchConnector
from harness.market import MarketDataProvider
from harness.research import BacktestSpec, FactorTest, factor_test
from harness.tools import Tool, ToolError, ToolInput, ToolResult
from harness_backtest import plan_run, replay_tool

log = structlog.get_logger("harness_api.backtests")

ProviderFactory = Callable[[], MarketDataProvider]  # sent to the workers, so it must pickle
_WAITING_PER_WORKER = 8


@dataclass(frozen=True, slots=True)
class RunPlan:
    spec: BacktestSpec
    version: int  # of the strategy
    sessions: int
    fingerprint: str


# --- inside a worker --------------------------------------------------------------------------

_provider: MarketDataProvider | None = None


def _start(factory: ProviderFactory) -> None:
    global _provider
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl-C is for the server, which stops us
    os.nice(10)  # requests come first when the machine is busy
    _provider = factory()


def loaded() -> MarketDataProvider:
    assert _provider is not None  # noqa: S101 - set by _start
    return _provider


def _warm() -> None:
    with suppress(ToolError):  # no prices loaded yet
        loaded().last_session()


def _plan(spec: BacktestSpec, version: int | None) -> RunPlan:
    plan = plan_run(loaded(), spec, version)
    return RunPlan(plan.spec, plan.strategy.version, plan.sessions, plan.fingerprint)


def _factor_test(factor: str, horizon: int, symbols: list[str], start: date | None) -> FactorTest:
    return factor_test(loaded(), factor, horizon=horizon, symbols=symbols, start=start)


def _tools(provider: MarketDataProvider) -> list[Tool]:
    return [*ResearchConnector(provider).tools(), replay_tool(provider)]


def _tool(name: str, arguments: ToolInput) -> ToolResult:
    tool = next(t for t in _tools(loaded()) if t.name == name)

    async def run() -> ToolResult:
        return await tool.handler(arguments)

    return asyncio.run(run())


# --- in the server ----------------------------------------------------------------------------


class Worker:
    def __init__(self, factory: ProviderFactory) -> None:
        self._factory = factory
        self._pool: ProcessPoolExecutor | None = None
        self._pid: int | None = None

    async def run[R](self, seconds: float, work: Callable[..., R], *args: Any) -> R:
        loop = asyncio.get_running_loop()
        if self._pool is None:
            # forkserver: a plain fork copies our threads' locks, and spawn imports all again.
            self._pool = ProcessPoolExecutor(
                1,
                mp_context=multiprocessing.get_context("forkserver"),
                initializer=_start,
                initargs=(self._factory,),
            )
            self._pid = await loop.run_in_executor(self._pool, os.getpid)
        async with asyncio.timeout(seconds):
            return await loop.run_in_executor(self._pool, work, *args)

    def stop(self, *, wait: bool = False) -> None:
        if self._pool is None:
            return
        if self._pid is not None:
            with suppress(ProcessLookupError):
                os.kill(self._pid, signal.SIGKILL)
        # Killed half way through sending a result, a worker leaves the pool's thread reading the
        # rest for ever, because our own copy of the pipe's writing end keeps it open.
        self._pool._result_queue._writer.close()  # type: ignore[attr-defined] # no public way
        self._pool.shutdown(wait=wait, cancel_futures=True)
        self._pool = self._pid = None


class BacktestPool:
    def __init__(self, factory: ProviderFactory, *, workers: int, timeout: float) -> None:
        self._timeout = timeout
        self._workers = [Worker(factory) for _ in range(workers)]
        self._free: asyncio.Queue[Worker] = asyncio.Queue()
        for worker in self._workers:
            self._free.put_nowait(worker)
        self._running: set[asyncio.Task[Any]] = set()

    async def plan(self, spec: BacktestSpec, version: int | None = None) -> RunPlan:
        """Check a spec for a background run. It reads every price, so not in this process."""
        return await self._run(_plan, spec, version)

    async def tool(self, name: str, arguments: ToolInput) -> ToolResult:
        return await self._run(_tool, name, arguments)

    async def factor_test(
        self, factor: str, horizon: int, symbols: list[str], start: date | None
    ) -> FactorTest:
        return await self._run(_factor_test, factor, horizon, symbols, start)

    async def warm_up(self) -> None:
        """Start the workers now, so the first backtest doesn't wait for them."""
        await asyncio.gather(*(self._run(_warm) for _ in self._workers))

    async def _run[R](self, work: Callable[..., R], *args: Any) -> R:
        if len(self._running) >= len(self._workers) * (1 + _WAITING_PER_WORKER):
            raise ToolError("Too many backtests are waiting. Try again in a moment.")
        # A task of its own: if the caller leaves, the worker is still tracked until it is done.
        task = asyncio.create_task(self._work(work, args))
        self._running.add(task)
        task.add_done_callback(self._forget)
        return await asyncio.shield(task)

    def _forget(self, task: asyncio.Task[Any]) -> None:
        self._running.discard(task)
        if not task.cancelled():
            task.exception()  # seen here, in case the caller has left

    async def _work[R](self, work: Callable[..., R], args: tuple[Any, ...]) -> R:
        worker = await self._free.get()
        try:
            for last_try in (False, True):
                try:
                    return await worker.run(self._timeout, work, *args)
                except BrokenProcessPool:
                    log.warning("backtest_worker_died", retry=not last_try)
                    worker.stop()
                    if last_try:
                        raise ToolError("The backtest stopped before it finished.") from None
                except TimeoutError:
                    worker.stop()
                    raise ToolError(
                        f"The backtest took longer than {self._timeout:g} seconds."
                    ) from None
            raise AssertionError("unreachable")
        finally:
            self._free.put_nowait(worker)

    async def close(self) -> None:
        for task in list(self._running):
            task.cancel()
        await asyncio.gather(*self._running, return_exceptions=True)
        for worker in self._workers:
            await asyncio.to_thread(worker.stop, wait=True)


class PooledResearchConnector(ResearchConnector):
    """The harness's research tools and the replay, run in the pool. Backtests are saved."""

    def __init__(
        self,
        provider: MarketDataProvider,
        pool: BacktestPool,
        before_run: Callable[[], Awaitable[None]],
        save: Callable[[dict[str, Any]], Awaitable[str]],
        more: Iterable[Tool] = (),
        use: Callable[[], AbstractAsyncContextManager[Any]] = nullcontext,
    ) -> None:
        """``use`` counts a backtest against the plan, or refuses it."""
        super().__init__(provider)
        self._pool = pool
        self._before_run = before_run
        self._save = save
        self._more = tuple(more)
        self._use = use

    def tools(self) -> list[Tool]:
        quick = [replace(tool, handler=self._handler(tool.name)) for tool in _tools(self._provider)]
        return [*quick, *self._more]

    def _handler(self, name: str) -> Callable[[Any], Awaitable[ToolResult]]:
        async def handle(arguments: ToolInput) -> ToolResult:
            await self._before_run()
            if name == "get_factor_ic":  # a look at the prices, not a backtest
                return await self._pool.tool(name, arguments)
            async with self._use():
                result = await self._pool.tool(name, arguments)
            if name == "run_backtest":
                data = {k: v for k, v in result.data.items() if k != "run_id"}
                run_id = await self._save(data)
                result.data = {"run_id": run_id, **data}
            return result

        return handle
