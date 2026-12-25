"""The core process: take an account's lease, then run commands on it until stopped.

Orders, fills, the ledger, positions and outgoing events are saved in one transaction with the
account. The relay then publishes the events.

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
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any, Literal

import structlog
import uvicorn
from fastapi import FastAPI
from fastapi import Request as HttpRequest
from harness.domain import Quantity, Quote
from harness.market import (
    MarketDataProvider,
    UnknownSymbol,
)
from harness.paper import Clock, OrderTicket, utc_now
from harness.tools import ToolError
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import ValidationError
from sqlalchemy import or_, select
from sqlalchemy.exc import SQLAlchemyError
from starlette.responses import Response

from harness_api.audit import Audit
from harness_api.bus import RedisBus
from harness_api.context import FIRST_ORGANISATION, Caller, acting_as, caller, set_caller
from harness_api.core.commands import (
    CancelOrder,
    CommandLoop,
    ConfirmDraft,
    ModifyOrder,
    PlaceOrder,
    Refresh,
    Request,
    ResetAccount,
    Sender,
    SetTradingState,
    not_writer,
)
from harness_api.core.company import Company
from harness_api.core.execution import Execution
from harness_api.core.halt import BY_COMMAND, BY_SERVER, Halt
from harness_api.core.india import indian_rules
from harness_api.core.lease import Lease, LeaseLost
from harness_api.core.recovery import Recovery, explain, refuse
from harness_api.core.relay import OutboxRelay
from harness_api.core.repository import Repository
from harness_api.db import (
    AuditRow,
    PaperAccountRow,
    create_engine,
    create_sessions,
    is_database_down,
    migrate,
)
from harness_api.http import DATABASE_DOWN, ApiError, error_response, json_response
from harness_api.intraday import LOOK_SECONDS, heard_prices, sample_trades
from harness_api.organisations import Organisations
from harness_api.paper import PaperService
from harness_api.prices import price_provider
from harness_api.runtime import settle
from harness_api.settings import Settings
from harness_api.telemetry import configure_logging, configure_tracing
from harness_api.tenancy import across
from harness_api.trader_accounts import AccountKey, TraderAccounts, account_id_of
from harness_api.us_shares import UsShares

log = structlog.get_logger("harness_api.core")

_MAX_BODY = 64 * 1024
_HALT_CHECK_SECONDS = 1.0


@dataclass(frozen=True, slots=True)
class MarketTrade:
    """A trade that may fill orders. It has no place in ``Command``: no caller can send a price."""

    quote: Quote
    quantity: Quantity | None


class _Match:
    """Let the newest sample prices fill waiting orders."""


class _Expire:
    """Look for orders whose session is over."""


class Core:
    def __init__(
        self,
        paper: PaperService,
        lease: Lease,
        run_dir: Path,
        execution: Execution | None = None,
        *,
        refresh_every: float = 5.0,
        price_wait: timedelta = timedelta(seconds=30),
        listens: bool = True,
    ) -> None:
        """``listens``: takes the calls of ``scripts/halt.sh``. Only the first account's does."""
        self.paper = paper
        self.organisation_id = paper.organisation_id
        self.stop_others: Callable[[str, str], Awaitable[None]] | None = None
        """Set by ``Fleet``: stops all the other accounts."""
        self._listens = listens
        self.refresh_every = refresh_every
        self.lease = lease
        self.recovery = Recovery(paper, execution, price_wait=price_wait)
        self.execution = execution
        self._database_down = False
        paper.repository = Repository(paper.account_id)
        self.limits_version: int | None = None
        """Set once the account is checked and its limits are loaded. Orders wait for that."""
        self.commands = CommandLoop(self._step, self.ready, self._refusal)
        self.halt = Halt(run_dir, self._stop_everyone, self._is_halted)
        paper.fence = lease.fence

    def ready(self) -> bool:
        return self.limits_version is not None and self.lease.holds()

    @property
    def phase(self) -> Literal["waiting", "recovering", "ready"]:
        """For the readiness answer. ``waiting`` is for the lease, or because it was missed."""
        if self.lease.token is None or not self.lease.holds():
            return "waiting"
        return "recovering" if self.limits_version is None else "ready"

    def _itself(self, trace_id: str = "", session: str = "") -> Caller:
        """Core's own work, on this one account."""
        return Caller(
            "system", trace_id=trace_id, session=session, organisation_id=self.organisation_id
        )

    def _refusal(self) -> ApiError:
        if self._database_down:
            return ApiError(503, "unavailable", DATABASE_DOWN)
        return not_writer()

    async def trade(self, quote: Quote, quantity: Quantity | None = None) -> None:
        """Let a trade fill the waiting orders. Before recovery is done it is only a price."""
        if self.execution is None:
            return
        self.execution.see(quote)
        if self.ready():
            await self.commands.submit(MarketTrade(quote, quantity))

    async def run(self, stop: asyncio.Event) -> None:
        """Until ``stop``. Raises ``LeaseLost``."""
        set_caller(self._itself())  # and with it every task that starts below
        await self._take(stop)
        if self.lease.token is None:  # stopped while waiting
            return
        log.info("lease_taken", account=self.lease.account_id, fence=self.lease.token)
        renewing = asyncio.create_task(self._renew(stop))
        watching: asyncio.Task[None] | None = None
        working: asyncio.Task[None] | None = None
        refreshing: asyncio.Task[None] | None = None
        expiring: asyncio.Task[None] | None = None
        matching: asyncio.Task[None] | None = None
        try:
            await self.recovery.run()
            await self.halt.check()  # before anything can trade
            if (reason := await self._missed_stop()) is not None:
                await self.stop_trading(BY_COMMAND, reason)
            self.limits_version = await self.paper.apply(
                lambda account: account.limits.version, "limits.load"
            )
            books = self.paper.books.status
            log.info("core_ready", limits_version=self.limits_version, books=books)
            settle()
            working = asyncio.create_task(self.commands.run())
            refreshing = asyncio.create_task(self._refresh())
            if self.execution is not None:
                expiring = asyncio.create_task(self._expire())
            elif self.paper.trades is not None:
                matching = asyncio.create_task(self._match())
            watching = asyncio.create_task(self._watch_halt_file())
            stopping = asyncio.create_task(stop.wait())
            async with self.halt.listen() if self._listens else contextlib.nullcontext():
                await asyncio.wait(
                    {working, renewing, watching, stopping}, return_when=asyncio.FIRST_COMPLETED
                )
            stopping.cancel()
        finally:
            if refreshing is not None:
                refreshing.cancel()
            if expiring is not None:
                expiring.cancel()
            if matching is not None:
                matching.cancel()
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
                self._database_down = False
            except LeaseLost:
                raise
            except Exception as error:  # ``holds`` turns False by itself; try again meanwhile
                self._database_down = isinstance(error, TimeoutError) or is_database_down(error)
                log.warning("lease_renewal_missed", error=type(error).__name__)

    async def _expire(self) -> None:
        while True:
            await asyncio.sleep(1)
            try:
                await self.commands.submit(_Expire())
            except (ApiError, SQLAlchemyError, OSError) as error:  # tried again in a second
                log.warning("expire_missed", error=type(error).__name__)

    async def _match(self) -> None:
        while True:
            await asyncio.sleep(LOOK_SECONDS)
            try:
                await self.commands.submit(_Match())
            except (ApiError, ToolError, SQLAlchemyError, OSError) as error:  # tried again
                log.warning("fills_missed", error=type(error).__name__)
            except Exception:
                log.exception("fills_failed")

    async def _step(self, request: Request | MarketTrade | _Expire | _Match) -> Any:
        """One turn of the command loop: the command, and what the execution adapter has to do."""
        execution = self.execution
        if isinstance(request, _Match):
            set_caller(self._itself())
            await self.halt.check()  # before anything can fill
            return await self.paper.match()
        if execution is None:
            assert isinstance(request, Request)  # noqa: S101 - nothing else is sent without one
            return await self._handle(request)
        set_caller(self._itself())  # reports are core's own work, whoever sent the last command
        if isinstance(request, MarketTrade):
            return await execution.on_trade(request.quote, request.quantity)
        if isinstance(request, _Expire):
            return await execution.expire()
        await execution.sync()  # an order is checked against every fill there is
        result = await self._handle(request)
        set_caller(self._itself(caller().trace_id))
        try:
            await execution.sync()
        except (ApiError, SQLAlchemyError, OSError) as error:
            # The command itself is saved. The rest is tried again before anything else is done.
            log.warning("execution_behind", error=type(error).__name__)
        return result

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

    async def _stop_everyone(self, by: str, reason: str) -> None:
        """Each account looks at the halt file itself. A call reaches only this one, so it passes it
        on, its own account first."""
        await self.stop_trading(by, reason)
        if by == BY_COMMAND and self.stop_others is not None:
            await self.stop_others(by, reason)

    async def stop_trading(self, by: str, reason: str) -> None:
        """Goes ahead of the waiting commands, so that none of them can start trading again."""
        self.commands.refuse_waiting(
            ApiError(409, "conflict", "Trading was stopped first. Nothing was changed.")
        )
        with acting_as(self._itself(session=by)):
            await self.paper.set_trading_state("HALTED", reason)
        log.warning("trading_halted", by=by, reason=reason)

    async def _missed_stop(self) -> str | None:
        """Why the server stopped everyone while this account was closed, or wasn't there yet.

        It counts until a person starts the first account again.
        """
        row, account = AuditRow, PaperAccountRow
        first = account_id_of(FIRST_ORGANISATION, self.paper.provider.name)
        if self.paper.account_id == first:
            return None
        with acting_as(Caller(organisation_id=FIRST_ORGANISATION)):
            async with self.paper.sessions() as session:
                state = await session.scalar(select(account.state).where(account.id == first))
        # Usually it isn't stopped, and then the whole log need not be searched.
        if (state or {}).get("trading_state", {}).get("state") != "HALTED":
            return None
        with across("audit"):
            async with self.paper.sessions() as session:
                started = row.action.in_(("trading.active", "trading.reducing"))
                last = await session.scalar(
                    select(row)
                    .where(row.target == first, or_(row.actor.in_(BY_SERVER), started))
                    .order_by(row.seq.desc())
                    .limit(1)
                )
                if last is None or last.actor not in BY_SERVER:
                    return None
                decided_since = await session.scalar(
                    select(row.seq)
                    .where(
                        row.target == self.paper.account_id,
                        row.action.startswith("trading."),
                        row.seq > last.seq,
                    )
                    .limit(1)
                )
        return None if decided_since is not None else last.reason

    async def _handle(self, request: Request) -> Any:
        if request.sender.organisation_id != self.organisation_id:  # ``Fleet`` picks by the sender
            raise not_writer()
        await self.halt.check()
        command, who = request.command, request.sender.caller()
        set_caller(who)
        if isinstance(command, PlaceOrder):
            if (first := await self.paper.placed(command.ticket)) is not None:
                return first
            return await self.paper.place(command.ticket)
        if isinstance(command, CancelOrder):
            if not await self.paper.has_order(command.order_id):
                raise ApiError(404, "not_found", "There is no paper order with that id.")
            return await self.paper.cancel(command.order_id)
        if isinstance(command, ModifyOrder):
            if not await self.paper.has_order(command.order_id):
                raise ApiError(404, "not_found", "There is no paper order with that id.")
            return await self.paper.modify(
                command.order_id,
                quantity=command.quantity,
                price=command.price,
                trigger_price=command.trigger_price,
            )
        if isinstance(command, ResetAccount):
            if not (report := await self.recovery.check()).ok:
                raise ApiError(409, "conflict", f"{explain(report)} Nothing was reset.")
            return await self.paper.reset(
                command.starting_cash, command.reason, command.starting_dollars
            )
        if isinstance(command, SetTradingState):
            if command.state != "HALTED" and self.halt.engaged():
                raise halt_file_there()
            if command.state != "HALTED" and not (report := await self.recovery.check()).ok:
                raise refuse(report)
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
        sender = Sender(kind="system", organisation_id=self.organisation_id)
        request = Request(command=Refresh(), sender=sender)
        while True:
            await asyncio.sleep(self.refresh_every)
            try:
                await self.commands.submit(request)
            except (ApiError, ToolError, SQLAlchemyError) as error:
                log.warning("refresh_failed", error=type(error).__name__)


def halt_file_there() -> ApiError:
    return ApiError(
        409, "conflict", "The halt file still stops trading. See docs/runbooks/kill-switch.md."
    )


def create_app(
    core: Core,
    secret: str,
    submit: Callable[[Request], Awaitable[Any]] | None = None,
    not_ready: Callable[[], int] = lambda: 0,
) -> FastAPI:
    """The internal port: ``POST /commands``, and health checks without the secret.

    ``submit`` runs a command on the right account; without it there is only ``core``. Whether this
    process is ready is up to the first account, because another one must not get it restarted.
    ``not_ready`` counts the others that take no commands or whose books don't match, and the
    readiness answer says how many.
    """
    run = submit or core.commands.submit
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    expected = f"Bearer {secret}".encode()

    @app.get("/healthz")
    async def healthz() -> Response:
        return json_response({"status": "ok"})

    @app.get("/readyz")
    async def readyz() -> Response:
        ready = core.ready()
        body = {
            "ready": ready,
            "state": core.phase,
            "books": core.paper.books.status,
            "limits_version": core.limits_version,
            "accounts_not_ready": not_ready(),
        }
        return json_response(body, 200 if ready else 503)

    @app.get("/metrics")
    async def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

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
            return json_response(await run(request))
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


async def main() -> int:
    settings = Settings()
    return await serve(settings, price_provider(settings.market_provider, settings.market_data_dir))


async def serve(
    settings: Settings,
    provider: MarketDataProvider,
    *,
    clock: Clock = utc_now,
    execution: Callable[[PaperService], Execution] | None = None,
    extend: Callable[[FastAPI, Core], None] = lambda app, core: None,
    price_wait: timedelta = timedelta(seconds=30),
) -> int:
    """Run ``core`` until it is told to stop. Returns the exit code.

    The app uses the first two only. A replayed day gives its own clock and ``execution``, and
    ``extend`` adds the route that its trades come in by.
    """
    from harness_api.core.fleet import Fleet  # it runs the ``Core`` above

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
        await Organisations(sessions).check()
        relay = None
        if settings.redis_url is not None:
            relay = OutboxRelay(sessions, RedisBus.from_url(settings.redis_url.get_secret_value()))
        audit, rules = (
            Audit(settings.code_version),
            indian_rules(provider, settings.instruments_file),
        )
        us = UsShares(sessions, provider, clock)
        # A replayed day brings its own prices.
        feed = heard_prices(provider, settings) if execution is None else None
        trades = sample_trades(provider, settings, feed, clock)
        holder = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"

        gates: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

        def open_account(key: AccountKey) -> Core:
            paper = PaperService(
                sessions,
                provider,
                audit,
                clock=clock,
                on_commit=relay.wake if relay is not None else lambda: None,
                rules=rules,
                **key._asdict(),
                trades=trades,
                gate=gates[key.organisation],
                rates=us.rates,
                abroad=us.open_to,
            )
            return Core(
                paper,
                Lease(sessions, paper.account_id, holder, settings.core_lease_seconds),
                settings.core_run_dir,
                None if execution is None else execution(paper),
                price_wait=price_wait,
                listens=key == first,
            )

        first = AccountKey(FIRST_ORGANISATION)
        core = open_account(first)
        fleet = Fleet(core, open_account, TraderAccounts(sessions), Company(sessions, audit))
        app = create_app(
            core, settings.core_secret.get_secret_value(), fleet.submit, fleet.not_ready
        )
        extend(app, core)
        server = _Server(
            uvicorn.Config(
                app,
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
        running = asyncio.create_task(fleet.run(stop))
        sending = None if relay is None else asyncio.create_task(relay.run(engine))
        hearing = None if feed is None else asyncio.create_task(feed.run())
        await asyncio.wait({serving, running}, return_when=asyncio.FIRST_COMPLETED)
        stop.set()
        try:
            await running
        except LeaseLost as error:
            log.error("lease_lost", reason=str(error))
            return 1
        finally:
            if hearing is not None:
                hearing.cancel()
                await asyncio.gather(hearing, return_exceptions=True)
            server.should_exit = True  # after the last replies are sent
            await serving
            if relay is not None and sending is not None:
                sending.cancel()  # what isn't sent yet is saved, and goes out after the next start
                await asyncio.gather(sending, return_exceptions=True)
                await relay.close()
        return 0
    finally:
        await engine.dispose()


__all__ = ["Core", "create_app", "main", "serve"]
