"""The customers of this installation. Which rows are whose is decided in ``tenancy``."""

from __future__ import annotations

from sqlalchemy import select

from harness_api.context import FIRST_ORGANISATION
from harness_api.db import OrganisationRow, Sessions


class Organisations:
    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions

    async def by_slug(self, slug: str | None) -> OrganisationRow | None:
        """The one whose sign-in address this is. Without an address, the first one."""
        which = (
            OrganisationRow.slug == slug
            if slug is not None
            else OrganisationRow.id == FIRST_ORGANISATION
        )
        async with self._sessions() as session:
            found: OrganisationRow | None = await session.scalar(
                select(OrganisationRow).where(which)
            )
        return found

    async def active(self) -> list[str]:
        """The ids of those that are not suspended."""
        query = select(OrganisationRow.id).where(OrganisationRow.suspended_at.is_(None))
        async with self._sessions() as session:
            return list(await session.scalars(query))
