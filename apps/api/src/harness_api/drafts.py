"""Orders the chat prepared. A draft changes nothing until its owner confirms it, once."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import structlog
from harness.paper import OrderTicket, OrderView
from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.audit import Audit
from harness_api.context import caller
from harness_api.db import OrderDraftRow, Sessions
from harness_api.http import ApiError

log = structlog.get_logger("harness_api.drafts")


class DraftTaken(Exception):
    """Someone else confirmed, dismissed or outwaited the draft first."""


class Drafts:
    def __init__(self, sessions: Sessions, audit: Audit, account_id: str, minutes: float) -> None:
        self._sessions = sessions
        self._audit = audit
        self._account_id = account_id
        self._life = timedelta(minutes=minutes)

    async def create(self, draft: dict[str, Any]) -> dict[str, Any]:
        """Save a checked draft and return it with its id and expiry."""
        now = datetime.now(UTC)
        draft_id = uuid.uuid4().hex
        # The order takes its idempotency key from the draft, never from the model.
        ticket = {**draft["ticket"], "client_order_id": f"draft-{draft_id}"}
        saved = {**draft, "id": draft_id, "ticket": ticket, "expires_at": now + self._life}
        async with self._sessions.begin() as session:
            await session.execute(
                insert(OrderDraftRow).values(
                    id=draft_id,
                    owner_id=caller().owner,
                    account_id=self._account_id,
                    conversation_id=caller().conversation or None,
                    ticket=ticket,
                    estimated_value=Decimal(str(draft["estimated_value"])),
                    estimated_charges=Decimal(str(draft["estimated_charges"])),
                    status="OPEN",
                    created_at=now,
                    expires_at=saved["expires_at"],
                )
            )
            await self._audit.add(
                session,
                "draft.create",
                target=draft_id,
                after={"id": draft_id, "ticket": ticket},
            )
        log.info("order_drafted", draft=draft_id)
        return {**saved, "expires_at": saved["expires_at"].isoformat()}

    async def _get(self, draft_id: str) -> OrderDraftRow:
        async with self._sessions() as session:
            row = await session.scalar(
                select(OrderDraftRow).where(
                    OrderDraftRow.id == draft_id,
                    OrderDraftRow.account_id == self._account_id,
                    OrderDraftRow.owner_id == caller().owner,
                )
            )
        if row is None:
            raise ApiError(404, "not_found", "There is no order draft with that id.")
        return row

    async def look(self, draft_id: str) -> tuple[OrderTicket, OrderView | None]:
        """The ticket, and the order if the draft was already confirmed."""
        row = await self._get(draft_id)
        ticket = OrderTicket.model_validate(row.ticket)
        if row.status == "CONFIRMED":
            return ticket, OrderView.model_validate(row.order)
        if row.status == "DISMISSED":
            raise ApiError(410, "draft_dismissed", "This draft was dismissed. Nothing was placed.")
        if row.expires_at <= datetime.now(UTC):
            raise ApiError(
                410, "draft_expired", "This draft expired. Nothing was placed. Ask for a new one."
            )
        return ticket, None

    async def claim(self, session: AsyncSession, draft_id: str) -> None:
        """Take the draft in the transaction that places the order. Only one caller can."""
        taken = await session.scalar(
            update(OrderDraftRow)
            .where(
                OrderDraftRow.id == draft_id,
                OrderDraftRow.status == "OPEN",
                OrderDraftRow.expires_at > datetime.now(UTC),
            )
            .values(status="CONFIRMED")
            .returning(OrderDraftRow.id)
        )
        if taken is None:
            raise DraftTaken

    async def record_order(self, session: AsyncSession, draft_id: str, order: OrderView) -> None:
        await session.execute(
            update(OrderDraftRow)
            .where(OrderDraftRow.id == draft_id)
            .values(order=order.model_dump(mode="json"))
        )

    async def dismiss(self, draft_id: str) -> None:
        async with self._sessions.begin() as session:
            done = await session.scalar(
                update(OrderDraftRow)
                .where(
                    OrderDraftRow.id == draft_id,
                    OrderDraftRow.account_id == self._account_id,
                    OrderDraftRow.owner_id == caller().owner,
                    OrderDraftRow.status == "OPEN",
                )
                .values(status="DISMISSED")
                .returning(OrderDraftRow.id)
            )
            if done is not None:
                await self._audit.add(
                    session, "draft.dismiss", target=draft_id, after={"id": draft_id}
                )
                return
        if (await self._get(draft_id)).status == "CONFIRMED":
            raise ApiError(409, "conflict", "This draft was already confirmed.")
