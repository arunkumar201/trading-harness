"""Runs one background process: logs, health checks, and a clean stop on SIGTERM or Ctrl-C.

``market``, ``worker`` and ``notifier`` each hand ``run`` their work. The API has a server of its
own.
"""

from __future__ import annotations

import asyncio
import contextlib
import gc
import os
import signal
import sys
import threading
from collections.abc import Awaitable, Callable, Iterator, Sequence
from typing import NoReturn

import structlog
import uvicorn
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from harness_api.settings import Settings
from harness_api.telemetry import configure_logging, configure_tracing

log = structlog.get_logger("harness_api.runtime")

# Docker kills a container 30 seconds after it asked it to stop (compose.yaml).
_STOP_SECONDS = 20.0
_EXIT_SECONDS = 28.0


def settle() -> None:
    """Call it once what stays for good is loaded. Python then no longer walks through all of it to
    look for garbage, which stopped the API for a third of a second with 500 stocks and for over a
    second with 5,000. ``gc.unfreeze`` undoes it."""
    gc.freeze()


async def _always() -> bool:
    return True


class Process:
    """What the work gets: the settings, when to stop, and a way to say that it is ready."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.stop = asyncio.Event()
        self._check: Callable[[], Awaitable[bool]] | None = None

    def ready(self, check: Callable[[], Awaitable[bool]] = _always) -> None:
        """Call this once the process can do its job. ``check`` is asked on every ``/readyz``."""
        self._check = check
        settle()

    async def is_ready(self) -> bool:
        return self._check is not None and not self.stop.is_set() and await self._check()


Work = Callable[[Process], Awaitable[None]]


def health_app(process: Process, routes: Sequence[Route] = ()) -> Starlette:
    async def healthz(_: Request) -> Response:
        return JSONResponse({"status": "ok"})

    async def readyz(_: Request) -> Response:
        ready = await process.is_ready()
        return JSONResponse({"ready": ready}, 200 if ready else 503)

    async def metrics(_: Request) -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return Starlette(
        routes=[
            Route("/healthz", healthz),
            Route("/readyz", readyz),
            Route("/metrics", metrics),
            *routes,
        ]
    )


class _Server(uvicorn.Server):
    """Leaves the signals to ``_serve``, so the health checks answer until the work has stopped."""

    @contextlib.contextmanager
    def capture_signals(self) -> Iterator[None]:
        yield


def run(
    name: str, work: Work, settings: Settings, port: int, *, routes: Sequence[Route] = ()
) -> NoReturn:
    """Exits with 0 after a clean stop, and with 1 when the work failed or ended by itself.

    ``routes`` are answered on the port of the health checks.
    """
    configure_logging(settings.log_level, settings.secret_values(), name)
    configure_tracing(name, settings.otel_exporter_otlp_endpoint)
    sys.exit(asyncio.run(_serve(name, work, settings, port, routes)))


async def _serve(
    name: str, work: Work, settings: Settings, port: int, routes: Sequence[Route]
) -> int:
    process = Process(settings)

    def stop() -> None:
        if process.stop.is_set():
            return
        log.info("process_stopping", process=name)
        process.stop.set()
        # A thread, because blocking code can hold up the event loop and Python's own exit.
        last_resort = threading.Timer(_EXIT_SECONDS, _give_up, (name,))
        last_resort.daemon = True
        last_resort.start()

    loop = asyncio.get_running_loop()
    for number in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(number, stop)

    server = _Server(
        uvicorn.Config(
            health_app(process, routes),
            host=settings.health_host,
            port=port,
            log_config=None,
            access_log=False,
            timeout_graceful_shutdown=2,
        )
    )
    serving = asyncio.create_task(server.serve())
    working = asyncio.ensure_future(work(process))
    stopping = asyncio.create_task(process.stop.wait())
    log.info("process_started", process=name, port=port)
    try:
        await asyncio.wait({working, stopping}, return_when=asyncio.FIRST_COMPLETED)
        asked = process.stop.is_set()
        async with asyncio.timeout(_STOP_SECONDS):
            await working
        if not asked:
            log.error("process_ended_early", process=name)
        return 0 if asked else 1
    except Exception:  # its own, or a TimeoutError because it did not stop in time
        log.exception("process_failed", process=name)
        return 1
    finally:
        stopping.cancel()
        server.should_exit = True
        await serving
        log.info("process_stopped", process=name)


def _give_up(name: str) -> None:
    log.error("process_stop_timed_out", process=name)
    os._exit(1)
