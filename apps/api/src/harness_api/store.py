"""Reads and writes for conversations and backtest runs.

Each caller finds only their own. Another person's id gives the same answer as one that isn't there.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import insert, select, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.context import caller
from harness_api.db import BacktestRow, ConversationRow, MessageRow, Sessions


def new_id() -> str:
    return uuid.uuid4().hex


async def _own[R: (ConversationRow, BacktestRow)](
    session: AsyncSession, table: type[R], row_id: str
) -> R | None:
    row = await session.get(table, row_id)
    return row if row is not None and row.owner_id == caller().owner else None


class ConversationStore:
    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions

    async def create(self, title: str) -> str:
        now = datetime.now(UTC)
        row = ConversationRow(
            id=new_id(), owner_id=caller().owner, title=title, created_at=now, updated_at=now
        )
        async with self._sessions.begin() as session:
            session.add(row)
        return row.id

    async def exists(self, conversation_id: str) -> bool:
        async with self._sessions() as session:
            return await _own(session, ConversationRow, conversation_id) is not None

    async def add_message(
        self,
        conversation_id: str,
        role: str,
        content: str,
        tool_calls: list[dict[str, Any]] | None = None,
    ) -> str:
        now = datetime.now(UTC)
        message_id = new_id()
        async with self._sessions.begin() as session:
            await session.execute(
                insert(MessageRow).values(
                    id=message_id,
                    conversation_id=conversation_id,
                    role=role,
                    content=content,
                    tool_calls=tool_calls or [],
                    created_at=now,
                )
            )
            await session.execute(
                update(ConversationRow)
                .where(ConversationRow.id == conversation_id)
                .values(updated_at=now)
            )
        return message_id

    async def history(self, conversation_id: str, limit: int) -> list[tuple[str, str]]:
        """The last ``limit`` messages as (role, text), oldest first."""
        if limit == 0:
            return []
        query = (
            select(MessageRow.role, MessageRow.content)
            .where(MessageRow.conversation_id == conversation_id)
            .order_by(MessageRow.seq.desc())
            .limit(limit)
        )
        async with self._sessions() as session:
            rows = (await session.execute(query)).all()
        return [(role, content) for role, content in reversed(rows) if content]

    async def list_recent(self, limit: int = 50) -> list[dict[str, Any]]:
        query = (
            select(ConversationRow)
            .where(ConversationRow.owner_id == caller().owner)
            .order_by(ConversationRow.updated_at.desc())
            .limit(limit)
        )
        async with self._sessions() as session:
            rows = (await session.scalars(query)).all()
        return [
            {
                "id": row.id,
                "title": row.title,
                "created_at": row.created_at,
                "updated_at": row.updated_at,
            }
            for row in rows
        ]

    async def get(self, conversation_id: str) -> dict[str, Any] | None:
        query = (
            select(MessageRow)
            .where(MessageRow.conversation_id == conversation_id)
            .order_by(MessageRow.seq)
        )
        async with self._sessions() as session:
            conversation = await _own(session, ConversationRow, conversation_id)
            if conversation is None:
                return None
            messages = (await session.scalars(query)).all()
        return {
            "id": conversation.id,
            "title": conversation.title,
            "messages": [
                {
                    "id": m.id,
                    "role": m.role,
                    "content": m.content,
                    "tool_calls": m.tool_calls,
                    "created_at": m.created_at,
                }
                for m in messages
            ],
        }


class BacktestStore:
    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions

    async def save(
        self, report: dict[str, Any], run_id: str | None = None, *, owner: str | None = None
    ) -> str:
        """Returns the run's id. A ``run_id`` that has a report keeps the one it has.

        A worker names the ``owner`` who asked for the run. Otherwise it is the caller's.
        """
        run_id = run_id or new_id()
        values = {
            "id": run_id,
            "owner_id": owner or caller().owner,
            "created_at": datetime.now(UTC),
            "strategy": report["spec"]["strategy"],
            "synthetic": report["meta"]["synthetic"],
            "metrics": report["metrics"],
            "report": report,
        }
        async with self._sessions.begin() as session:
            on_postgres = session.get_bind().dialect.name == "postgresql"
            add = postgresql.insert if on_postgres else sqlite.insert
            await session.execute(add(BacktestRow).values(values).on_conflict_do_nothing())
        return run_id

    async def exists(self, run_id: str) -> bool:
        """For the worker: whoever the run belongs to."""
        async with self._sessions() as session:
            found = await session.scalar(select(BacktestRow.id).where(BacktestRow.id == run_id))
            return found is not None

    async def list_recent(self, limit: int = 50) -> list[dict[str, Any]]:
        # The report column can be large, so the list leaves it out.
        query = (
            select(
                BacktestRow.id,
                BacktestRow.created_at,
                BacktestRow.strategy,
                BacktestRow.metrics,
                BacktestRow.synthetic,
            )
            .where(BacktestRow.owner_id == caller().owner)
            .order_by(BacktestRow.created_at.desc())
            .limit(limit)
        )
        async with self._sessions() as session:
            return [dict(row._mapping) for row in (await session.execute(query)).all()]

    async def get(self, run_id: str) -> dict[str, Any] | None:
        async with self._sessions() as session:
            row = await _own(session, BacktestRow, run_id)
        if row is None:
            return None
        return {"id": row.id, "created_at": row.created_at, "report": row.report}
