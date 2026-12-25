"""Files that a person adds to a question. They are data for the answer, never instructions.

A file belongs to whoever uploaded it. It waits unsent until a question takes it, and then goes
with that message: deleting the chat deletes it.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import PurePosixPath
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import undefer

from harness_api.context import caller
from harness_api.db import ChatAttachmentRow, MessageRow, Sessions
from harness_api.http import ApiError
from harness_api.store import new_id

UNSENT_FOR = timedelta(hours=24)
_IMAGES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
_DOCUMENTS = {".pdf": "application/pdf"}
_TEXTS = {".txt": "text/plain", ".csv": "text/csv", ".md": "text/markdown"}


@dataclass(frozen=True, slots=True)
class FileLimits:
    file_bytes: int
    text_bytes: int
    message_files: int
    message_bytes: int
    person_bytes: int


@dataclass(frozen=True, slots=True)
class Attached:
    name: str
    media_type: str
    data: bytes


def _starts_as(media_type: str, data: bytes) -> bool:
    """The first bytes of the file, so that a name alone can't pass one kind off as another."""
    match media_type:
        case "image/png":
            return data.startswith(b"\x89PNG\r\n\x1a\n")
        case "image/jpeg":
            return data.startswith(b"\xff\xd8\xff")
        case "image/webp":
            return data.startswith(b"RIFF") and data[8:12] == b"WEBP"
        case "application/pdf":
            return data.startswith(b"%PDF-")
    if b"\x00" in data:
        return False
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def _check(name: str, data: bytes, limits: FileLimits) -> tuple[str, str]:
    """The name to keep and the kind of the file, or a refusal."""
    name = PurePosixPath(name.replace("\\", "/")).name.strip()
    name = "".join(c for c in name if c.isprintable())[-200:]
    ending = PurePosixPath(name).suffix.lower()
    media_type = (_IMAGES | _DOCUMENTS | _TEXTS).get(ending)
    if media_type is None:
        raise ApiError(422, "invalid_request", "Add a PNG, JPEG, WebP, PDF, TXT, CSV or MD file.")
    most = limits.text_bytes if ending in _TEXTS else limits.file_bytes
    if len(data) > most:
        raise ApiError(413, "payload_too_large", f"{name} is over {_size(most)}.")
    if not data or not _starts_as(media_type, data):
        raise ApiError(422, "invalid_request", f"{name} is not a readable {ending[1:]} file.")
    return name, media_type


def _size(count: int) -> str:
    return f"{count // (1024 * 1024)} MB" if count >= 1024 * 1024 else f"{count // 1024} KB"


def described(row: ChatAttachmentRow | Any) -> dict[str, Any]:
    return {"id": row.id, "name": row.name, "media_type": row.media_type, "size": row.size}


class AttachmentStore:
    def __init__(self, sessions: Sessions, limits: FileLimits) -> None:
        self._sessions = sessions
        self.limits = limits

    async def add(self, name: str, data: bytes) -> dict[str, Any]:
        name, media_type = _check(name, data, self.limits)
        now = datetime.now(UTC)
        owner = caller().owner
        row = ChatAttachmentRow(
            id=new_id(),
            owner_id=owner,
            name=name,
            media_type=media_type,
            size=len(data),
            data=data,
            created_at=now,
        )
        async with self._sessions.begin() as session:
            # ponytail: unsent files go when anyone here uploads again. A scheduled job, if the
            # space of an organisation that stopped uploading ever matters.
            await session.execute(
                delete(ChatAttachmentRow).where(
                    ChatAttachmentRow.message_id.is_(None),
                    ChatAttachmentRow.created_at < now - UNSENT_FOR,
                )
            )
            used = await session.scalar(
                select(func.coalesce(func.sum(ChatAttachmentRow.size), 0)).where(
                    ChatAttachmentRow.owner_id == owner
                )
            )
            if (used or 0) + len(data) > self.limits.person_bytes:
                raise ApiError(
                    413,
                    "payload_too_large",
                    f"Your files would pass {_size(self.limits.person_bytes)}. "
                    "Delete a chat that holds some.",
                )
            session.add(row)
        return described(row)

    async def get(self, attachment_id: str) -> ChatAttachmentRow | None:
        """With its bytes. Only your own."""
        query = (
            select(ChatAttachmentRow)
            .options(undefer(ChatAttachmentRow.data))
            .where(
                ChatAttachmentRow.id == attachment_id,
                ChatAttachmentRow.owner_id == caller().owner,
            )
        )
        async with self._sessions() as session:
            return await session.scalar(query)

    async def remove(self, attachment_id: str) -> bool:
        async with self._sessions.begin() as session:
            found = await session.scalar(
                delete(ChatAttachmentRow)
                .where(
                    ChatAttachmentRow.id == attachment_id,
                    ChatAttachmentRow.owner_id == caller().owner,
                )
                .returning(ChatAttachmentRow.id)
            )
        return found is not None

    async def check(self, ids: Sequence[str], again_in: str | None) -> None:
        """Refuse a message whose files aren't yours, are sent already or are too much.

        ``again_in`` is the chat of a retry or an edit, whose files may be sent a second time.
        """
        if not ids:
            return
        most = self.limits
        if len(set(ids)) > most.message_files:
            raise ApiError(
                422, "invalid_request", f"A message takes {most.message_files} files at most."
            )
        query = (
            select(ChatAttachmentRow.size, ChatAttachmentRow.message_id, MessageRow.conversation_id)
            .outerjoin(MessageRow, MessageRow.id == ChatAttachmentRow.message_id)
            .where(ChatAttachmentRow.id.in_(set(ids)), ChatAttachmentRow.owner_id == caller().owner)
        )
        async with self._sessions() as session:
            rows = (await session.execute(query)).all()
        usable = [r for r in rows if r.message_id is None or r.conversation_id == again_in]
        if len(usable) != len(set(ids)):
            raise ApiError(404, "not_found", "A file of this message is no longer there.")
        if sum(r.size for r in usable) > most.message_bytes:
            raise ApiError(
                413,
                "payload_too_large",
                f"The files of one message may be {_size(most.message_bytes)} together.",
            )

    async def send(self, ids: Sequence[str], message_id: str) -> list[Attached]:
        """Give the waiting files to this message. Returns all that the message now holds."""
        async with self._sessions.begin() as session:
            if ids:
                await session.execute(
                    update(ChatAttachmentRow)
                    .where(
                        ChatAttachmentRow.id.in_(ids),
                        ChatAttachmentRow.owner_id == caller().owner,
                        ChatAttachmentRow.message_id.is_(None),
                    )
                    .values(message_id=message_id)
                )
            rows = await session.scalars(
                select(ChatAttachmentRow)
                .options(undefer(ChatAttachmentRow.data))
                .where(ChatAttachmentRow.message_id == message_id)
                .order_by(ChatAttachmentRow.created_at, ChatAttachmentRow.id)
            )
            return [Attached(r.name, r.media_type, r.data) for r in rows]
