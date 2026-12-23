"""The core process: take the lease, then run commands on the account until stopped.

It waits while another process holds the lease, and exits when the lease is lost.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import secrets
import signal
import socket
import uuid
from pathlib import Path
from typing import Any

import structlog
import uvicorn
from fastapi import FastAPI
from fastapi import Request as HttpRequest
from harness.market import (
    BhavcopyProvider,
    MarketDataProvider,
    SyntheticProvider,
    UnknownSymbol,
)
from harness.paper import OrderTicket
from harness.tools import ToolError
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from starlette.responses import Response

from harness_api.audit import Audit
from harness_api.context import Caller, set_caller
from harness_api.core.commands import (
    CancelOrder,
    CommandLoop,
    ConfirmDraft,
    PlaceOrder,
    Refresh,
    Request,
    Sender,
    SetTradingState,
)
from harness_api.core.halt import Halt
from harness_api.core.lease import Lease, LeaseLost
from harness_api.db import create_engine, create_sessions, is_database_down, migrate
from harness_api.http import DATABASE_DOWN, ApiError, error_response, json_response
from harness_api.paper import PaperService
from harness_api.settings import Settings
from harness_api.telemetry import configure_logging, configure_tracing

log = structlog.get_logger("harness_api.core")

_MAX_BODY = 64 * 1024
_HALT_CHECK_SECONDS = 1.0


class Core:
    def __init__(
        self, paper: PaperService, lease: Lease, run_dir: Path, refresh_every: float = 5.0
    ) -> None:
        self.paper = paper
        self.refresh_every = refresh_every
        self.lease = lease
        self.limits_version: int | None = None
        """Set once the account is checked and its limits are loaded. Orders wait for that."""
        self.commands = CommandLoop(self._handle, self.ready)
        self.halt = Halt(run_dir, self._stop_trading, self._is_halted)
        paper.fence = lease.fence

    def ready(self) -> bool:
        return self.limits_version is not None and self.lease.holds()

    async def run(self, stop: asyncio.Event) -> None:
        """Until ``stop``. Raises ``LeaseLost``."""
        await self._take(stop)
        if self.lease.token is None:  # stopped while waiting
            return
        log.info("lease_taken", account=self.lease.account_id, fence=self.lease.token)
        renewing = asyncio.create_task(self._renew(stop))
        watching: asyncio.Task[None] | None = None
        working: asyncio.Task[None] | None = None
        refreshing: asyncio.Task[None] | None = None
        try:
            books = await self.paper.recover()
            if books.status == "unreadable":
                raise RuntimeError(books.detail)
            await self.halt.check()  # before anything can trade
            self.limits_version = await self.paper.apply(
                lambda account: account.limits.version, "limits.load"
            )
            log.info("core_ready", limits_version=self.limits_version, books=books.status)
            working = asyncio.create_task(self.commands.run())
            refreshing = asyncio.create_task(self._refresh())
            watching = asyncio.create_task(self._watch_halt_file())
            stopping = asyncio.create_task(stop.wait())
            async with self.halt.listen():
                await asyncio.wait(
                    {working, renewing, watching, stopping}, return_when=asyncio.FIRST_COMPLETED
                )
            stopping.cancel()
        finally:
            if refreshing is not None:
                refreshing.cancel()
            self.commands.stop()
            # The command being run is finished first: the fence decides whether it is saved.
            try:
                if working is not None:
                    await working
                if renewing.done():
                    renewing.result()
                if watching is not None and watching.done():
                    watching.result()
            finally:
                if watching is not None:
                    watching.cancel()
                renewing.cancel()
                with contextlib.suppress(SQLAlchemyError, OSError):
                    await self.lease.release()  # if this fails, it expires by itself

    async def _take(self, stop: asyncio.Event) -> None:
        waiting = False
        while not stop.is_set():
            try:
                if await self.lease.try_take():
                    return
                if not waiting:
                    waiting = True
                    log.info("core_waiting", account=self.lease.account_id)
            except (SQLAlchemyError, OSError) as error:
                log.warning("lease_unreachable", error=type(error).__name__)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), min(1.0, self.lease.renew_every))

    async def _renew(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            await asyncio.sleep(self.lease.renew_every)
            try:
                async with asyncio.timeout(self.lease.renew_every):
                    await self.lease.renew()
            except LeaseLost:
                raise
            except Exception as error:  # ``holds`` turns False by itself; try again meanwhile
                log.warning("lease_renewal_missed", error=type(error).__name__)

    async def _watch_halt_file(self) -> None:
        while True:
            await asyncio.sleep(_HALT_CHECK_SECONDS)
            try:
                await self.halt.check()
            except LeaseLost:
                raise
            except Exception as error:  # the file stays, so the next round tries again
                log.error("halt_not_saved", error=type(error).__name__)

    async def _is_halted(self) -> bool:
        return (await self.paper.look())[0] == "HALTED"

    async def _stop_trading(self, by: str, reason: str) -> None:
        """Goes ahead of the waiting commands, so that none of them can start trading again."""
        self.commands.refuse_waiting(
            ApiError(409, "conflict", "Trading was stopped first. Nothing was changed.")
        )
        set_caller(Caller("system", session=by))
        await self.paper.set_trading_state("HALTED", reason)
        log.warning("trading_halted", by=by, reason=reason)

    async def _handle(self, request: Request) -> Any:
        await self.halt.check()
        command, who = request.command, request.sender.caller()
        set_caller(who)
        if isinstance(command, PlaceOrder):
            return await self.paper.place(command.ticket)
        if isinstance(command, CancelOrder):
            if not await self.paper.has_order(command.order_id):
                raise ApiError(404, "not_found", "There is no paper order with that id.")
            return await self.paper.cancel(command.order_id)
        if isinstance(command, SetTradingState):
            if command.state != "HALTED" and self.halt.engaged():
                raise ApiError(
                    409,
                    "conflict",
                    "The halt file still stops trading. See docs/runbooks/kill-switch.md.",
                )
            return await self.paper.set_trading_state(command.state, command.reason)
        if isinstance(command, ConfirmDraft):
            return await self.paper.confirm(command.draft_id, command.draft_hash)
        if isinstance(command, Refresh):
            return await self.paper.snapshot()
        limits = (await self.paper.set_limits(command.limits, command.reason)).limits
        self.limits_version = limits.version
        return limits

    async def _refresh(self) -> None:
        """Book the fills that new prices bring, also when nobody is looking at the account."""
        request = Request(command=Refresh(), sender=Sender(kind="system"))
        while True:
            await asyncio.sleep(self.refresh_every)
            try:
                await self.commands.submit(request)
            except (ApiError, ToolError, SQLAlchemyError) as error:
                log.warning("refresh_failed", error=type(error).__name__)


def create_app(core: Core, secret: str) -> FastAPI:
    """The internal port: ``POST /commands``, and health checks without the secret."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    expected = f"Bearer {secret}".encode()

    @app.get("/healthz")
    async def healthz() -> Response:
        return json_response({"status": "ok"})

    @app.get("/readyz")
    async def readyz() -> Response:
        ready = core.ready()
        body = {"ready": ready, "limits_version": core.limits_version}
        return json_response(body, 200 if ready else 503)

    @app.post("/commands")
    async def command(http: HttpRequest) -> Response:
        given = http.headers.get("authorization", "").encode()
        if not secrets.compare_digest(given, expected):
            return error_response(401, "unauthorized", "The shared secret is missing or wrong.")
        body = bytearray()
        async for chunk in http.stream():
            body += chunk
            if len(body) > _MAX_BODY:
                return error_response(413, "payload_too_large", "The command is too large.")
        try:
            request = _keyed(
                Request.model_validate_json(bytes(body)), http.headers.get("idempotency-key")
            )
            return json_response(await core.commands.submit(request))
        except ValidationError:
            return error_response(422, "invalid_request", "The command isn't valid.")
        except ApiError as error:
            return error_response(error.status, error.code, error.message)
        except UnknownSymbol as error:
            return error_response(404, "unknown_symbol", str(error))
        except ToolError as error:
            if isinstance(request.command, PlaceOrder | ConfirmDraft):  # as the API itself answers
                return error_response(400, "tool_error", str(error))
            return error_response(409, "conflict", str(error))
        except SQLAlchemyError as error:
            if not is_database_down(error):
                log.exception("command_failed")
                return error_response(500, "internal_error", "The command failed.")
            return error_response(503, "unavailable", DATABASE_DOWN)
        except Exception:
            log.exception("command_failed")
            return error_response(500, "internal_error", "The command failed.")

    return app


def _keyed(request: Request, key: str | None) -> Request:
    """Make the idempotency key the order's own id, which the account saves with the order."""
    command = request.command
    if not isinstance(command, PlaceOrder):
        return request
    given = command.ticket.client_order_id
    if not key or (given and given != key):
        raise ApiError(422, "invalid_request", "An order needs one Idempotency-Key.")
    if key.startswith("draft-"):
        raise ApiError(422, "invalid_request", "The Idempotency-Key can't start with draft-.")
    ticket = OrderTicket.model_validate(command.ticket.model_dump() | {"client_order_id": key})
    return request.model_copy(update={"command": PlaceOrder(ticket=ticket)})


class _Server(uvicorn.Server):
    """Signals are handled by ``main``, so that the lease is given back after the server."""

    @contextlib.contextmanager
    def capture_signals(self) -> Any:
        yield


def _provider(kind: str) -> MarketDataProvider:
    return BhavcopyProvider() if kind == "bhavcopy" else SyntheticProvider()


async def main() -> int:
    settings = Settings()
    configure_logging(settings.log_level, settings.secret_values(), "core")
    configure_tracing("core", settings.otel_exporter_otlp_endpoint)
    url = settings.database_url.get_secret_value()
    if settings.core_secret is None or not url.startswith("postgresql"):
        log.error("core_not_configured", needs="CORE_SECRET and a PostgreSQL DATABASE_URL")
        return 2
    engine = create_engine(url, settings.database_pool_size)
    try:
        if settings.auto_migrate:
            await migrate(engine)
        sessions = create_sessions(engine)
        paper = PaperService(
            sessions, _provider(settings.market_provider), Audit(settings.code_version)
        )
        holder = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
        lease = Lease(sessions, paper.account_id, holder, settings.core_lease_seconds)
        core = Core(paper, lease, settings.core_run_dir)
        server = _Server(
            uvicorn.Config(
                create_app(core, settings.core_secret.get_secret_value()),
                host=settings.core_host,
                port=settings.core_port,
                log_config=None,
                access_log=False,
            )
        )
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for number in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(number, stop.set)
        serving = asyncio.create_task(server.serve())
        running = asyncio.create_task(core.run(stop))
        await asyncio.wait({serving, running}, return_when=asyncio.FIRST_COMPLETED)
        stop.set()
        try:
            await running
        except LeaseLost as error:
            log.error("lease_lost", reason=str(error))
            return 1
        finally:
            server.should_exit = True  # after the last replies are sent
            await serving
        return 0
    finally:
        await engine.dispose()


__all__ = ["Core", "create_app", "main"]
