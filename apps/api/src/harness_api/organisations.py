"""The customers of this installation. Which rows are whose is decided in ``tenancy``."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime

from harness.markets import Market, get_market
from sqlalchemy import exists, func, insert, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from harness_api.audit import Audit
from harness_api.context import FIRST_ORGANISATION, PLATFORM, acting_as, caller
from harness_api.db import AuditRow, OrganisationRow, PaperOrderRow, Sessions, UserRow
from harness_api.http import ApiError
from harness_api.tenancy import current_organisation

OPEN_MARKETS = ("NSE",)
"""The home markets a company may choose for now, and so its countries. ``US_SAMPLE_MARKET`` shows
made-up US shares, but opens no country here."""
SETTINGS_CHANGED = "organisation.settings"


class NotKeptApart(RuntimeError):
    """There are several organisations, and this database can't keep them apart."""


@dataclass(frozen=True, slots=True)
class CompanySettings:
    """Where a company is and what it trades: the defaults of everyone there."""

    country: str
    home_market: str
    currency: str
    time_zone: str

    @classmethod
    def of(cls, row: OrganisationRow) -> CompanySettings:
        return cls(row.country, row.home_market, row.currency, row.time_zone)

    @classmethod
    def at(cls, market: Market) -> CompanySettings:
        return cls(market.country, market.code, market.currency, market.time_zone.key)


def home_markets() -> list[Market]:
    return [get_market(code) for code in OPEN_MARKETS]


class Organisations:
    def __init__(
        self, sessions: Sessions, audit: Audit | None = None, *, allow_more: bool = False
    ) -> None:
        self._sessions = sessions
        self._audit = audit
        self._allow_more = allow_more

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

    async def by_id(self, organisation: str) -> OrganisationRow | None:
        async with self._sessions() as session:
            found: OrganisationRow | None = await session.get(OrganisationRow, organisation)
        return found

    async def active(self) -> list[str]:
        """The ids of those that are not suspended."""
        query = select(OrganisationRow.id).where(OrganisationRow.suspended_at.is_(None))
        async with self._sessions() as session:
            return list(await session.scalars(query))

    # --- where the caller's own one is --------------------------------------------------------

    async def settings(self) -> tuple[CompanySettings, bool]:
        """Those of the caller's organisation, and whether it has traded."""
        async with self._sessions() as session:
            row = await session.get_one(OrganisationRow, current_organisation())
            return CompanySettings.of(row), await _has_traded(session)

    async def set_settings(self, wanted: CompanySettings) -> None:
        """The first time counts as an answer in the guide, also when it changes nothing."""
        _check_open(wanted)
        async with self._sessions.begin() as session:
            row = await session.get_one(
                OrganisationRow, current_organisation(), with_for_update=True
            )
            before = CompanySettings.of(row)
            # shortcut: a first trade at this very moment is not seen, which matters once a
            # second currency opens. Lock the paper account here then.
            if wanted.currency != before.currency and await _has_traded(session):
                raise ApiError(409, "conflict", CURRENCY_LOCKED)
            old, new = asdict(before), asdict(wanted)
            changed = [name for name in new if new[name] != old[name]]
            answered = await session.scalar(
                select(exists().where(AuditRow.action == SETTINGS_CHANGED))
            )
            if answered and not changed:
                return
            words = [
                f"{name.replace('_', ' ')} from {old[name]} to {new[name]}" for name in changed
            ]
            if self._audit is not None:
                await self._audit.add(
                    session,
                    SETTINGS_CHANGED,
                    target=row.slug,
                    before=old,
                    after=new,
                    reason=", ".join(words) or "Confirmed as they were",
                )
            await session.execute(
                update(OrganisationRow).where(OrganisationRow.id == row.id).values(**new)
            )

    # --- keeping them apart -------------------------------------------------------------------

    async def _weakness(self) -> str | None:
        """Why this database can't hold a second organisation, if it can't."""
        async with self._sessions() as session:
            if session.get_bind().dialect.name != "postgresql":
                return "Only PostgreSQL can hold more than one organisation."
            if await session.scalar(
                text("SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user")
            ):
                return "The app signs in to PostgreSQL as a login that row security doesn't bind."
            open_tables = await session.scalars(
                text(
                    "SELECT table_name FROM information_schema.columns c JOIN pg_class p "
                    "ON p.oid = to_regclass(quote_ident(c.table_name)) "
                    "WHERE c.table_schema = 'public' AND c.column_name = 'organisation_id' "
                    "AND c.table_name <> 'login_attempts' "
                    "AND NOT (p.relrowsecurity AND p.relforcerowsecurity) ORDER BY 1"
                )
            )
            if found := open_tables.all():
                return f"These tables have no row security: {', '.join(found)}."
        return None

    async def check(self) -> None:
        """At a start: refuse to serve several organisations that the database doesn't separate."""
        async with self._sessions() as session:
            count = await session.scalar(select(func.count()).select_from(OrganisationRow))
        if (count or 0) > 1 and (why := await self._weakness()) is not None:
            raise NotKeptApart(why)

    async def why_no_more(self) -> str | None:
        """What stands in the way of another organisation."""
        if not self._allow_more:
            return (
                "This server is set up for one organisation. Before another one comes in, have its "
                "isolation tested by somebody outside, then set MORE_ORGANISATIONS=true."
            )
        return await self._weakness() or await self._owns_tables()

    async def _owns_tables(self) -> str | None:
        """An owner could turn row security off. The rows are apart all the same, so organisations
        that are there already go on."""
        async with self._sessions() as session:
            owns = await session.scalar(
                text(
                    "SELECT EXISTS (SELECT FROM pg_class WHERE "
                    "relnamespace = 'public'::regnamespace "
                    "AND relkind IN ('r', 'p') AND pg_has_role(current_user, relowner, 'MEMBER'))"
                )
            )
        if not owns:
            return None
        return (
            "The app signs in to PostgreSQL as the owner of its tables. Give the migrations a "
            "login of their own: see Database roles in infra/README.md."
        )

    # --- the operator -------------------------------------------------------------------------

    async def all(self) -> list[tuple[OrganisationRow, int]]:
        """Each one with how many people it has. That number is all an operator sees of them."""
        async with self._sessions() as session:
            rows = list(
                await session.scalars(select(OrganisationRow).order_by(OrganisationRow.created_at))
            )
        return [(row, await self._people(row.id)) for row in rows]

    async def _people(self, organisation: str) -> int:
        with acting_as(replace(caller(), organisation_id=organisation)):
            async with self._sessions() as session:
                return await session.scalar(select(func.count()).select_from(UserRow)) or 0

    async def add(self, slug: str, name: str) -> OrganisationRow:
        if (why := await self.why_no_more()) is not None:
            raise ApiError(409, "conflict", why)
        row = OrganisationRow(
            id=uuid.uuid4().hex,
            slug=slug,
            name=name,
            created_at=datetime.now(UTC),
            suspended_at=None,
            closed_at=None,
            us_shares=False,
            **asdict(CompanySettings.at(get_market("NSE"))),
        )
        values = {c.name: getattr(row, c.name) for c in OrganisationRow.__table__.columns}
        try:
            async with self._as_platform() as session:
                await self._note(session, "organisation.add", row.slug, {"name": name})
                await session.execute(insert(OrganisationRow).values(values))
        except IntegrityError:
            raise ApiError(409, "conflict", "That address is taken.") from None
        return row

    async def change(
        self,
        slug: str,
        *,
        name: str | None = None,
        suspended: bool | None = None,
        closed: bool | None = None,
    ) -> OrganisationRow:
        """A suspended one can't sign in or trade. Nothing of it is deleted. A closed one is
        suspended too, and ``customer_file`` may delete it after a while."""
        row = await self.by_slug(slug)
        if row is None:
            raise no_such()
        if (suspended or closed) and row.id == FIRST_ORGANISATION:
            raise ApiError(409, "conflict", "The first organisation can't be suspended or closed.")
        if closed is not None:
            suspended = closed
        after: dict[str, object] = {}
        values: dict[str, object] = {}
        if name is not None and name != row.name:
            after["name"] = values["name"] = name
        if suspended is not None and suspended != (row.suspended_at is not None):
            after["suspended"] = suspended
            values["suspended_at"] = datetime.now(UTC) if suspended else None
        if closed is not None and closed != (row.closed_at is not None):
            after["closed"] = closed
            values["closed_at"] = datetime.now(UTC) if closed else None
        elif suspended is False and row.closed_at is not None:  # open again, so not closed either
            after["closed"], values["closed_at"] = False, None
        if values:
            async with self._as_platform() as session:
                # The row before the log, as in ``set_settings``. Else the two can lock each other.
                await session.execute(
                    update(OrganisationRow).where(OrganisationRow.id == row.id).values(**values)
                )
                await self._note(session, "organisation.change", row.slug, after)
        changed = await self.by_slug(slug)
        assert changed is not None  # noqa: S101 - no route removes one
        return changed

    async def note_plan(self, slug: str, asked: dict[str, object]) -> None:
        """That an operator set this one's plan or limits. ``billing`` does it."""
        async with self._as_platform() as session:
            await self._note(session, "organisation.plan", slug, asked)

    @asynccontextmanager
    async def _as_platform(self) -> AsyncIterator[AsyncSession]:
        """What is done to an organisation as such is on the platform's own log."""
        with acting_as(replace(caller(), organisation_id=PLATFORM)):
            async with self._sessions.begin() as session:
                yield session

    async def _note(
        self, session: AsyncSession, action: str, slug: str, after: dict[str, object]
    ) -> None:
        if self._audit is not None:
            await self._audit.add(session, action, target=slug, after=after)


def no_such() -> ApiError:
    return ApiError(404, "not_found", "There is no organisation with that address.")


CURRENCY_LOCKED = (
    "The base currency can't change any more, because this company has traded. Its cash, orders "
    "and results are all counted in it."
)


async def _has_traded(session: AsyncSession) -> bool:
    # This copy of the orders is written with and without a core process. ``fills`` is not.
    filled = or_(
        PaperOrderRow.status.in_(("PARTIAL", "COMPLETE")),
        PaperOrderRow.detail["filled_quantity"].as_integer() > 0,  # cancelled halfway
    )
    # Not ``exists().where(filled)``: an OR alone doesn't name the table to ``tenancy``, which then
    # leaves out whose orders to look at.
    return bool(await session.scalar(select(exists(select(PaperOrderRow.id).where(filled)))))


def _check_open(wanted: CompanySettings) -> None:
    there = [market for market in home_markets() if market.country == wanted.country]
    if not there:
        raise ApiError(422, "invalid_request", "That country is not open yet.")
    if wanted.home_market not in {market.code for market in there}:
        raise ApiError(422, "invalid_request", "That market is not open in that country.")
    if wanted.currency not in {market.currency for market in there}:
        raise ApiError(422, "invalid_request", "No market of that country trades in that currency.")
    if wanted.time_zone not in {market.time_zone.key for market in there}:
        raise ApiError(422, "invalid_request", "That is not the time zone of that country.")
