"""The commands ``core`` takes, the loop that runs them one at a time, and the API's client."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Annotated, Any, Literal

import httpx
import structlog
from harness.money import Rupees
from harness.paper import OrderTicket, OrderView, TradingState
from harness.risk import RiskLimits
from pydantic import BaseModel, ConfigDict, Field

from harness_api.context import FIRST_ORGANISATION, Caller, Kind, Role, acting_as, caller
from harness_api.core.lease import LeaseLost
from harness_api.http import ApiError

log = structlog.get_logger("harness_api.core")

QUEUE_SIZE = 100
"""How many commands may wait. A stop is taken above it."""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PlaceOrder(_Model):
    type: Literal["PlaceOrder"] = "PlaceOrder"
    ticket: OrderTicket


class CancelOrder(_Model):
    type: Literal["CancelOrder"] = "CancelOrder"
    order_id: str = Field(min_length=1, max_length=64)


class ModifyOrder(_Model):
    """What is None stays as it is."""

    type: Literal["ModifyOrder"] = "ModifyOrder"
    order_id: str = Field(min_length=1, max_length=64)
    quantity: int | None = None
    price: Rupees | None = None
    trigger_price: Rupees | None = None


class ResetAccount(_Model):
    type: Literal["ResetAccount"] = "ResetAccount"
    starting_cash: Rupees = Field(gt=0)
    reason: str = Field(min_length=1, max_length=500)


class SetTradingState(_Model):
    type: Literal["SetTradingState"] = "SetTradingState"
    state: TradingState
    reason: str = Field(min_length=1, max_length=500)


class SetLimits(_Model):
    type: Literal["SetLimits"] = "SetLimits"
    limits: RiskLimits
    reason: str = Field(min_length=1, max_length=500)


class ConfirmDraft(_Model):
    type: Literal["ConfirmDraft"] = "ConfirmDraft"
    draft_id: str = Field(min_length=1, max_length=64)
    draft_hash: str = Field(min_length=1, max_length=64)


class Refresh(_Model):
    """Load new prices and book what they fill. ``core`` sends this to itself."""

    type: Literal["Refresh"] = "Refresh"


Command = Annotated[
    PlaceOrder
    | ModifyOrder
    | CancelOrder
    | SetTradingState
    | SetLimits
    | ResetAccount
    | ConfirmDraft
    | Refresh,
    Field(discriminator="type"),
]


class Sender(_Model):
    """Who asked, as the API saw it. ``core`` believes it because of the shared secret."""

    kind: Kind
    role: Role | None = None
    user: str = Field(default="", max_length=32)
    session: str = Field(default="", max_length=64)
    fresh: bool = False
    conversation: str = Field(default="", max_length=64)
    trace_id: str = Field(default="", max_length=64)
    user_id: str = Field(default="", max_length=32)
    organisation_id: str = Field(default=FIRST_ORGANISATION, min_length=1, max_length=32)

    def caller(self) -> Caller:
        return Caller(**self.model_dump())


class Request(_Model):
    command: Command
    sender: Sender


def not_writer() -> ApiError:
    return ApiError(503, "not_writer", "This process doesn't own the account. Nothing was changed.")


class CommandLoop:
    """One task runs the commands, one after another, in the order they arrived."""

    def __init__(
        self,
        handle: Callable[[Any], Awaitable[Any]],
        writable: Callable[[], bool],
        refusal: Callable[[], ApiError] = not_writer,
    ) -> None:
        self._handle = handle
        self._writable = writable
        self._refusal = refusal
        self._queue: asyncio.Queue[tuple[Any, asyncio.Future[Any]] | None] = asyncio.Queue()
        self._stopped = False

    async def submit(self, request: Any) -> Any:
        if self._stopped or not self._writable():
            raise self._refusal()
        command = getattr(request, "command", None)
        stops = isinstance(command, SetTradingState) and command.state == "HALTED"
        if self._queue.qsize() >= QUEUE_SIZE and not stops:  # a flood must not block a stop
            raise ApiError(503, "unavailable", "Too many commands are waiting.")
        done: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._queue.put_nowait((request, done))  # no await before this: arrival is the order
        return await done

    def stop(self) -> None:
        """Refuse new and waiting commands. The one running is finished first."""
        self.refuse_waiting(not_writer())
        self._stopped = True
        self._queue.put_nowait(None)

    def refuse_waiting(self, error: ApiError) -> None:
        """Drop the commands that wait. The one running goes on."""
        while not self._stopped and not self._queue.empty():
            if (item := self._queue.get_nowait()) is not None:
                _fail(item[1], error)

    async def run(self) -> None:
        """Until ``stop``. Raises ``LeaseLost`` when the database refuses a write."""
        while (item := await self._queue.get()) is not None:
            request, done = item
            try:
                if not self._writable():
                    raise self._refusal()
                result = await self._handle(request)
            except LeaseLost:
                _log(request, not_writer())
                _fail(done, not_writer())
                self.stop()
                raise
            except Exception as error:
                _log(request, error)
                _fail(done, error)
            else:
                _log(request, result)
                if not done.done():
                    done.set_result(result)


def _log(request: Any, outcome: Any) -> None:
    """One line for each command, in the trace of whoever sent it.

    Prices and core's own refresh every few seconds would bury the rest, so they have none.
    """
    if not isinstance(request, Request) or isinstance(request.command, Refresh):
        return
    with acting_as(request.sender.caller()):
        name = request.command.type
        if isinstance(outcome, Exception):
            error = outcome.code if isinstance(outcome, ApiError) else type(outcome).__name__
            log.info("command_refused", command=name, error=error)
        elif isinstance(outcome, OrderView):
            log.info("command_done", command=name, order=outcome.id, status=outcome.status)
        else:
            log.info("command_done", command=name)


def _fail(done: asyncio.Future[Any], error: Exception) -> None:
    if not done.done():  # the request may have gone away
        done.set_exception(error)


class CoreClient:
    """How the API sends a command to ``core``."""

    def __init__(
        self,
        url: str,
        secret: str,
        timeout: float = 25.0,  # above the time core allows a save
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._http = httpx.AsyncClient(
            base_url=url,
            headers={"Authorization": f"Bearer {secret}"},
            timeout=timeout,
            transport=transport,
            trust_env=False,  # the secret never goes through a proxy
        )

    async def send(self, command: Command, idempotency_key: str | None = None) -> Any:
        """Run ``command`` as the current caller. The key is needed to place an order.

        Nothing is retried here. After ``outcome_unknown``, send the same key again.
        """
        who = caller()
        sender = Sender(
            kind=who.kind,
            role=who.role,
            user=who.user,
            session=who.session,
            fresh=who.fresh,
            conversation=who.conversation,
            trace_id=who.trace_id,
            user_id=who.user_id,
            organisation_id=who.organisation_id,
        )
        try:
            reply = await self._http.post(
                "/commands",
                content=Request(command=command, sender=sender).model_dump_json(),
                headers={"Idempotency-Key": idempotency_key} if idempotency_key else {},
            )
        except (httpx.ConnectError, httpx.ConnectTimeout) as error:
            raise ApiError(
                503,
                "core_unavailable",
                "Trading can't be reached, so nothing was changed. The account can still be read.",
            ) from error
        except httpx.HTTPError as error:
            raise ApiError(
                503, "outcome_unknown", "We can't tell whether that was done. Check the account."
            ) from error
        if reply.is_success:
            return reply.json()
        try:
            failure = reply.json()["error"]
            code, message = failure["code"], failure["message"]
        except (ValueError, KeyError, TypeError):  # not core's answer: a wrong URL or a proxy
            raise ApiError(
                503, "outcome_unknown", "We can't tell whether that was done. Check the account."
            ) from None
        raise ApiError(reply.status_code, code, message)

    async def close(self) -> None:
        await self._http.aclose()
