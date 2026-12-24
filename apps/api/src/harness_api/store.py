"""Reads and writes for conversations and backtest runs.

Each caller finds only their own. Another person's id gives the same answer as one that isn't there.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, insert, or_, select, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.context import caller
from harness_api.db import (
    BacktestRow,
    ChatAttachmentRow,
    ConversationRow,
    MessageRow,
    Sessions,
)


def new_id() -> str:
    return uuid.uuid4().hex


async def _own[R: (ConversationRow, BacktestRow)](
    session: AsyncSession, table: type[R], row_id: str
) -> R | None:
    row = await session.get(table, row_id)
    return row if row is not None and row.owner_id == caller().owner else None


def _summary(row: ConversationRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "title": row.title,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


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

    async def rename(self, conversation_id: str, title: str) -> dict[str, Any] | None:
        async with self._sessions.begin() as session:
            row = await _own(session, ConversationRow, conversation_id)
            if row is None:
                return None
            row.title = title
            return _summary(row)

    async def delete(self, conversation_id: str) -> bool:
        """Its messages go with it. Orders, alerts and runs that came from it stay."""
        async with self._sessions.begin() as session:
            if await _own(session, ConversationRow, conversation_id) is None:
                return False
            await session.execute(
                delete(ConversationRow).where(ConversationRow.id == conversation_id)
            )
        return True

    async def last_turn(self, conversation_id: str) -> tuple[str, list[str]] | None:
        """The last question, and the names of the tools that its answer ran."""
        query = (
            select(MessageRow.role, MessageRow.content, MessageRow.tool_calls)
            .where(MessageRow.conversation_id == conversation_id)
            .order_by(MessageRow.seq.desc())
        )
        tools: list[str] = []
        async with self._sessions() as session:
            for role, content, calls in await session.execute(query.limit(8)):
                if role == "user":
                    return content, tools
                tools += [call["name"] for call in calls]
        return None

    async def drop_last_turn(self, conversation_id: str, question: str) -> list[str]:
        """Forget the last question and its answer, for a retry. Leaves another question alone.

        Returns the question's files, which now wait for the message that takes its place."""
        newest = (
            select(MessageRow.seq, MessageRow.content)
            .where(MessageRow.conversation_id == conversation_id, MessageRow.role == "user")
            .order_by(MessageRow.seq.desc())
            .limit(1)
        )
        async with self._sessions.begin() as session:
            row = (await session.execute(newest)).first()
            if row is None or row.content != question:
                return []
            gone = select(MessageRow.id).where(
                MessageRow.conversation_id == conversation_id, MessageRow.seq >= row.seq
            )
            kept = await session.scalars(
                update(ChatAttachmentRow)
                .where(ChatAttachmentRow.message_id.in_(gone))
                .values(message_id=None)
                .returning(ChatAttachmentRow.id)
            )
            ids = list(kept)
            await session.execute(
                delete(MessageRow).where(
                    MessageRow.conversation_id == conversation_id, MessageRow.seq >= row.seq
                )
            )
        return ids

    async def list_recent(self, search: str = "", limit: int = 100) -> list[dict[str, Any]]:
        """Newest first. ``search`` looks in the titles and in what was written."""
        query = select(ConversationRow).where(ConversationRow.owner_id == caller().owner)
        if words := search.strip():
            query = query.where(
                or_(
                    ConversationRow.title.icontains(words, autoescape=True),
                    ConversationRow.id.in_(
                        select(MessageRow.conversation_id)
                        .join(ConversationRow, ConversationRow.id == MessageRow.conversation_id)
                        .where(
                            ConversationRow.owner_id == caller().owner,
                            MessageRow.content.icontains(words, autoescape=True),
                        )
                    ),
                )
            )
        query = query.order_by(ConversationRow.updated_at.desc()).limit(limit)
        async with self._sessions() as session:
            rows = (await session.scalars(query)).all()
        return [_summary(row) for row in rows]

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
            files: dict[str, list[dict[str, Any]]] = {}
            of_these = (
                select(ChatAttachmentRow)
                .where(ChatAttachmentRow.message_id.in_([m.id for m in messages]))
                .order_by(ChatAttachmentRow.created_at, ChatAttachmentRow.id)
            )
            for f in await session.scalars(of_these):
                files.setdefault(str(f.message_id), []).append(
                    {"id": f.id, "name": f.name, "media_type": f.media_type, "size": f.size}
                )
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
                    "attachments": files.get(m.id, []),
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
                func.coalesce(BacktestRow.report["engine"].as_string(), "quick").label("engine"),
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
