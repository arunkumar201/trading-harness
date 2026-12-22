"""The paper account, kept in the database and safe under concurrent use.

Every change runs the same way: load the newest saved state, apply the change, and save it only
if nobody else saved in between. A lock keeps this process in order, and the version number keeps
several processes in order. If the save fails, the change never happened.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, cast

import structlog
from harness.connectors import PaperConnector
from harness.market import MarketDataProvider
from harness.paper import AccountSnapshot, PaperAccount
from harness.tools import ToolError
from sqlalchemy import insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.db import PaperAccountRow, PaperOrderRow, Sessions

log = structlog.get_logger("harness_api.paper")

_ATTEMPTS = 8
State = dict[str, Any]


class PaperService:
    def __init__(self, sessions: Sessions, provider: MarketDataProvider) -> None:
        self._sessions = sessions
        self.provider = provider
        # Demo and real prices never share an account.
        self.account_id = f"default-{provider.name}"
        self._lock = asyncio.Lock()
        self._saved: tuple[int, State] | None = None

    async def snapshot(self) -> AccountSnapshot:
        return await self.apply(lambda account: account.snapshot())

    async def apply[R](self, change: Callable[[PaperAccount], R]) -> R:
        """Run ``change`` on the account and save the outcome.

        ``change`` may run more than once if another process saves first, always on a fresh
        account, so it must not have effects outside the account.
        """
        # Shielded, so a client that disconnects can't stop a save half way.
        return await asyncio.shield(asyncio.ensure_future(self._apply(change)))

    async def _apply[R](self, change: Callable[[PaperAccount], R]) -> R:
        async with self._lock:
            for attempt in range(_ATTEMPTS):
                async with self._sessions() as session:
                    version, before = await self._load(session)
                    outcome, after = await asyncio.to_thread(self._work, before, change)
                    if after == before:
                        return outcome
                    if await self._save(session, version, before, after):
                        self._saved = (version + 1, after)
                        return outcome
                log.info("paper_conflict", attempt=attempt)
                self._saved = None
                await asyncio.sleep(0.005 * 2**attempt)
        raise ToolError("The paper account is busy. Try again in a moment.")

    def _work[R](
        self, before: State | None, change: Callable[[PaperAccount], R]
    ) -> tuple[R, State]:
        account = (
            PaperAccount(self.provider)
            if before is None
            else PaperAccount.from_state(before, self.provider)
        )
        return change(account), account.to_state()

    async def _load(self, session: AsyncSession) -> tuple[int, State | None]:
        version = await session.scalar(
            select(PaperAccountRow.version).where(PaperAccountRow.id == self.account_id)
        )
        if version is None:
            return 0, None
        # The state is only read again when another process has changed it.
        if self._saved is not None and self._saved[0] == version:
            return self._saved
        row = (
            await session.execute(
                select(PaperAccountRow.version, PaperAccountRow.state).where(
                    PaperAccountRow.id == self.account_id
                )
            )
        ).one()
        self._saved = (row.version, row.state)
        return self._saved

    async def _save(
        self, session: AsyncSession, version: int, before: State | None, after: State
    ) -> bool:
        now = datetime.now(UTC)
        if before is None:
            try:
                await session.execute(
                    insert(PaperAccountRow).values(
                        id=self.account_id, version=1, state=after, updated_at=now
                    )
                )
            except IntegrityError:  # another process created it first
                await session.rollback()
                return False
        else:
            changed = await session.execute(
                update(PaperAccountRow)
                .where(PaperAccountRow.id == self.account_id, PaperAccountRow.version == version)
                .values(version=version + 1, state=after, updated_at=now)
                .returning(PaperAccountRow.version)
            )
            if changed.first() is None:
                await session.rollback()
                return False
        await self._copy_orders(session, before, after)
        await session.commit()
        return True

    async def _copy_orders(self, session: AsyncSession, before: State | None, after: State) -> None:
        old = {order["id"]: order for order in (before or {}).get("orders", [])}
        added = []
        for order in after["orders"]:
            previous = old.get(order["id"])
            if previous is None:
                added.append(
                    {
                        "account_id": self.account_id,
                        "id": order["id"],
                        "symbol": order["symbol"],
                        "side": order["side"],
                        "quantity": order["quantity"],
                        "status": order["status"],
                        "placed_at": order["placed_at"],
                        "detail": order,
                    }
                )
            elif previous != order:
                await session.execute(
                    update(PaperOrderRow)
                    .where(
                        PaperOrderRow.account_id == self.account_id,
                        PaperOrderRow.id == order["id"],
                    )
                    .values(status=order["status"], detail=order)
                )
        if added:
            await session.execute(insert(PaperOrderRow), added)


@dataclass(frozen=True, slots=True)
class _Prices:
    provider: MarketDataProvider


class StoredPaperConnector(PaperConnector):
    """The harness's paper tools, with every read and change going through the database.

    The base class reaches the account only through ``read`` and ``change``, and otherwise asks it
    just for its price provider. So no account is held here, and none can go out of date.
    """

    def __init__(self, service: PaperService) -> None:
        super().__init__(cast("PaperAccount", _Prices(service.provider)))
        self._service = service

    async def read[T](self, action: Callable[[PaperAccount], T]) -> T:
        return await self._service.apply(action)

    async def change[T](self, action: Callable[[PaperAccount], T]) -> T:
        return await self._service.apply(action)
