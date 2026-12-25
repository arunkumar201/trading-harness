"""The paper account when ``core`` owns it: writes are sent there, reads come from the database."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from decimal import Decimal
from typing import Any

import structlog
from harness.paper import AccountSnapshot, OrderTicket, OrderView, PaperAccount, TradingState
from harness.risk import RiskLimits
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.core.commands import (
    CancelOrder,
    Command,
    ConfirmDraft,
    CoreClient,
    ModifyOrder,
    PlaceOrder,
    ResetAccount,
    SetLimits,
    SetTradingState,
)
from harness_api.errors import ERROR_CODES
from harness_api.http import ApiError
from harness_api.paper import PaperService, Step

log = structlog.get_logger("harness_api.core")

_READS = frozenset({"account.refresh", "account.recover"})


class ReadPaperService(PaperService):
    """For a process that must not write the account, such as the worker. It shows the saved account
    at today's prices and saves nothing, so an order can show as filled a moment before it is
    booked."""

    async def _apply[R](
        self,
        change: Callable[[PaperAccount], R],
        action: str,
        reason: str | None,
        first: Step | None = None,
        last: Callable[[AsyncSession, R], Awaitable[None]] | None = None,
    ) -> R:
        if action not in _READS:
            raise RuntimeError(f"{action} changes the account, which only core may do")
        async with asyncio.timeout(20), self._lock:
            async with self._sessions() as session:
                company_rules = await self._company_rules(session)
                abroad = await self._open_abroad(session)
                _, state = await self._load(session)
            outcome, *_ = await asyncio.to_thread(self._work, state, change, company_rules, abroad)
            return outcome

    async def orders(
        self, limit: int, before: str | None = None
    ) -> tuple[list[OrderView], str | None]:
        return await self._saved_orders(limit, before)


class CorePaperService(ReadPaperService):
    """Reads don't need ``core``. Every change is sent to it."""

    def __init__(self, *args: Any, core: CoreClient, **options: Any) -> None:
        super().__init__(*args, **options)
        self._core = core

    async def place(self, ticket: OrderTicket) -> OrderView:
        return OrderView.model_validate(
            await self._send(PlaceOrder(ticket=ticket), ticket.client_order_id)
        )

    async def cancel(self, order_id: str) -> OrderView:
        return OrderView.model_validate(await self._send(CancelOrder(order_id=order_id)))

    async def modify(
        self,
        order_id: str,
        *,
        quantity: int | None = None,
        price: Decimal | None = None,
        trigger_price: Decimal | None = None,
    ) -> OrderView:
        command = ModifyOrder(
            order_id=order_id, quantity=quantity, price=price, trigger_price=trigger_price
        )
        return OrderView.model_validate(await self._send(command))

    async def reset(
        self, starting_cash: Decimal, reason: str, starting_dollars: Decimal | None = None
    ) -> AccountSnapshot:
        command = ResetAccount(
            starting_cash=starting_cash, starting_dollars=starting_dollars, reason=reason
        )
        return AccountSnapshot.model_validate(await self._send(command))

    async def set_trading_state(self, state: TradingState, reason: str) -> AccountSnapshot:
        try:
            answer = await self._send(SetTradingState(state=state, reason=reason))
        except ApiError as error:
            # The company stops before its accounts do, so a stop can hold while this one is away.
            if state == "HALTED" and error.status == 503:
                shown = await self.snapshot()
                if shown.trading_state == "HALTED":
                    return shown
            raise
        return AccountSnapshot.model_validate(answer)

    async def set_limits(self, limits: RiskLimits, reason: str) -> AccountSnapshot:
        await self._send(SetLimits(limits=limits, reason=reason))
        return await self.snapshot()

    async def confirm(self, draft_id: str, seen_hash: str) -> OrderView:
        command = ConfirmDraft(draft_id=draft_id, draft_hash=seen_hash)
        return OrderView.model_validate(await self._send(command))

    async def _send(self, command: Command, key: str | None = None) -> Any:
        try:
            return await self._core.send(command, key)
        except ApiError as error:
            if error.status == 401:  # our secret, not the person's login
                log.error("core_refused_the_secret")
                raise ApiError(
                    503, "core_unavailable", "Trading isn't set up right, so nothing was changed."
                ) from error
            if error.code not in ERROR_CODES:  # a newer core
                raise ApiError(error.status, "error", error.message) from error
            raise

    async def close(self) -> None:
        await self._core.close()
