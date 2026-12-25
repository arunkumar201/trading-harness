"""Orders the chat prepared. A draft changes nothing until its owner confirms it, once."""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import structlog
from harness.paper import OrderTicket, OrderView
from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.audit import Audit
from harness_api.context import caller
from harness_api.db import AuditRow, OrderDraftRow, Sessions
from harness_api.http import ApiError
from harness_api.telemetry import trace_id, traced

log = structlog.get_logger("harness_api.drafts")


class DraftTaken(Exception):
    """Someone else confirmed, dismissed or outwaited the draft first."""


def draft_hash(account_id: str, ticket: OrderTicket) -> str:
    """Names exactly what a person agrees to. Any change to the order gives another hash."""
    order = ticket.model_dump(mode="json", exclude={"client_order_id"})
    return hashlib.sha256(json.dumps([account_id, order], sort_keys=True).encode()).hexdigest()


class Drafts:
    def __init__(self, sessions: Sessions, audit: Audit, account_id: str, minutes: float) -> None:
        self._sessions = sessions
        self._audit = audit
        self._account_id = account_id
        self._life = timedelta(minutes=minutes)

    async def create(self, draft: dict[str, Any]) -> dict[str, Any]:
        """Save a checked draft and return it with its id, hash and expiry."""
        now = datetime.now(UTC)
        draft_id = uuid.uuid4().hex
        # The order takes its idempotency key from the draft, never from the model.
        ticket = {**draft["ticket"], "client_order_id": f"draft-{draft_id}"}
        saved = {
            **draft,
            "id": draft_id,
            "ticket": ticket,
            "draft_hash": self._hash(ticket),
            "expires_at": now + self._life,
        }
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

    async def waiting(self) -> list[dict[str, Any]]:
        """The caller's own drafts that a person can still confirm, newest first."""
        async with self._sessions() as session:
            rows = await session.scalars(
                select(OrderDraftRow)
                .where(
                    OrderDraftRow.account_id == self._account_id,
                    OrderDraftRow.owner_id == caller().owner,
                    OrderDraftRow.status == "OPEN",
                    OrderDraftRow.expires_at > datetime.now(UTC),
                )
                .order_by(OrderDraftRow.created_at.desc())
            )
            return [
                {
                    "id": row.id,
                    "ticket": row.ticket,
                    "estimated_value": row.estimated_value,
                    "estimated_charges": row.estimated_charges,
                    "draft_hash": self._hash(row.ticket),
                    "expires_at": row.expires_at,
                }
                for row in rows
            ]

    def _hash(self, ticket: dict[str, Any]) -> str:
        return draft_hash(self._account_id, OrderTicket.model_validate(ticket))

    def _check_seen(self, ticket: dict[str, Any], seen_hash: str) -> None:
        # Always from the saved order, so a change can't leave an old hash behind.
        if self._hash(ticket) != seen_hash:
            raise ApiError(
                409,
                "draft_changed",
                "This draft is not the order you were shown, so this press placed nothing. "
                "Ask for a new one.",
            )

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

    async def _trace(self, draft_id: str) -> str | None:
        """The trace that made the caller's draft. Its audit row, saved with the draft, has it."""
        async with self._sessions() as session:
            found: str | None = await session.scalar(
                select(AuditRow.trace_id)
                .join(OrderDraftRow, OrderDraftRow.id == AuditRow.target)
                .where(
                    OrderDraftRow.id == draft_id,
                    OrderDraftRow.account_id == self._account_id,
                    OrderDraftRow.owner_id == caller().owner,
                    AuditRow.action == "draft.create",
                    AuditRow.at >= OrderDraftRow.created_at,  # this column has an index
                )
            )
        return found

    @asynccontextmanager
    async def confirming(self, draft_id: str) -> AsyncIterator[None]:
        """Confirm the draft inside this, so that the order has the trace of the chat message."""
        made_in = await self._trace(draft_id) or trace_id()
        log.info("draft_confirm", draft=draft_id, continues=made_in)
        # No span: the viewer would put it in the trace of the confirm's own request.
        with traced("confirm", made_in, record=False):
            yield
            log.info("draft_confirmed", draft=draft_id)

    async def look(self, draft_id: str, seen_hash: str) -> tuple[OrderTicket, OrderView | None]:
        """The ticket the person saw, and the order if the draft was already confirmed."""
        row = await self._get(draft_id)
        if row.status == "DISMISSED":
            raise ApiError(410, "draft_dismissed", "This draft was dismissed. Nothing was placed.")
        if row.status == "OPEN" and row.expires_at <= datetime.now(UTC):
            raise ApiError(
                410, "draft_expired", "This draft expired. Nothing was placed. Ask for a new one."
            )
        self._check_seen(row.ticket, seen_hash)
        placed = OrderView.model_validate(row.order) if row.status == "CONFIRMED" else None
        return OrderTicket.model_validate(row.ticket), placed

    async def claim(self, session: AsyncSession, draft_id: str, seen_hash: str) -> None:
        """Take the draft in the transaction that places the order. Only one caller can."""
        taken = await session.scalar(
            update(OrderDraftRow)
            .where(
                OrderDraftRow.id == draft_id,
                OrderDraftRow.status == "OPEN",
                OrderDraftRow.expires_at > datetime.now(UTC),
            )
            .values(status="CONFIRMED")
            .returning(OrderDraftRow.ticket)
        )
        if taken is None:
            raise DraftTaken
        self._check_seen(taken, seen_hash)  # it may have changed since the look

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
                .returning(OrderDraftRow.ticket)
            )
            if done is not None:
                await self._audit.add(
                    session,
                    "draft.dismiss",
                    target=draft_id,
                    after={"id": draft_id, "ticket": done},
                )
                return
        if (await self._get(draft_id)).status == "CONFIRMED":
            raise ApiError(409, "conflict", "This draft was already confirmed.")
