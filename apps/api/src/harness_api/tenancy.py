"""Keeps the customers of one installation apart: the one place that decides whose rows are found.

Every customer row has an ``organisation_id``. ``TenantSession`` adds "of the caller's organisation"
to each query, change and delete, and the column's default fills it in on each new row, so no query
has to remember it. On PostgreSQL the same organisation is also set for each transaction, and row
security refuses the rows of any other (``migrations.isolation``). That also covers plain SQL, which
nothing here can see.

The organisation comes from ``Caller``, which comes from the login: never from a header, an address
or the chat.

A few jobs of the app itself have to look at more than one organisation, such as finding out whose
session a cookie is. Each has a name in ``Purpose`` and opens the tables in ``OPENS``, nothing else.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from typing import Any, Literal

from sqlalchemy import ColumnElement, String, event, text
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.orm import Mapped, ORMExecuteState, Session, mapped_column, with_loader_criteria

from harness_api.context import FIRST_ORGANISATION, caller

Purpose = Literal[
    "sign_in", "jobs", "research", "outbox", "audit", "invitation", "goals", "lead_messages"
]
"""Why a piece of work may see more than one organisation."""

OPENS: dict[Purpose, frozenset[str]] = {
    # A cookie or a ticket says who someone is, before it is known where they belong.
    "sign_in": frozenset({"users", "login_sessions", "company_login_steps", "mcp_keys"}),
    # A worker takes the next job, whoever asked for it, and then works as that organisation.
    "jobs": frozenset({"jobs"}),
    "research": frozenset({"research_runs"}),
    # One relay keeps the events of all accounts in order.
    "outbox": frozenset({"outbox"}),
    # One chain of hashes runs through the rows of all, so only the whole of it can be checked.
    "audit": frozenset({"audit_log"}),
    # A link says which organisation it is for only once it is found by its secret.
    "invitation": frozenset({"invitations"}),
    # The worker finds out whose goals are due, and then works as each of them.
    "goals": frozenset({"goals"}),
    # The app finds out who wants the evening's leads, and then works as each organisation.
    "lead_messages": frozenset({"lead_message_choices"}),
}

SHARED = frozenset(
    {
        # The same for everyone, and written by the platform: prices, news, models and forecasts.
        "bars",
        "daily_price_days",
        "world_events",
        "world_event_impacts",
        "models",
        "forecasts",
        "lead_days",
        "macro_values",
        "listings",
        "listing_syncs",
        # The platform's own.
        "organisations",
        "login_attempts",
        "audit_head",
        "processed_events",
        "account_leases",
        "integrations",
        "integration_status",
        "backup_runs",
        # Found only by a secret, or by the id of a user who was found first.
        "login_steps",
        "recovery_codes",
    }
)
"""Tables without an organisation. A test fails on a table that is neither here nor a ``Tenant``."""

ELSEWHERE = frozenset({"research_runs", "research_events"})
"""Customers' tables that a package reads with its own SQL. It gets the organisation from us."""

_across: ContextVar[Purpose | Literal[""]] = ContextVar("harness_across", default="")


def current_organisation() -> str:
    return caller().organisation_id


@contextmanager
def across(purpose: Purpose) -> Iterator[None]:
    """Work of the app itself, over all organisations, on the tables that ``purpose`` opens.

    Open the database session inside it: what a transaction may see is set when it begins.
    """
    token = _across.set(purpose)
    try:
        yield
    finally:
        _across.reset(token)


class Tenant:
    """Mixin for a table whose rows belong to a customer."""

    organisation_id: Mapped[str] = mapped_column(
        String(32), default=current_organisation, server_default=FIRST_ORGANISATION
    )

    @classmethod
    def of(cls, organisation: str) -> ColumnElement[bool]:
        """The rows of ``organisation``."""
        return cls.organisation_id == organisation


class TenantSession(Session):
    """A session that only finds the rows of the caller's organisation."""


def _opened(cls: Any, purpose: Purpose | Literal[""]) -> bool:
    return purpose != "" and cls.__tablename__ in OPENS[purpose]


@event.listens_for(TenantSession, "do_orm_execute")
def _only_ours(state: ORMExecuteState) -> None:
    if not (state.is_select or state.is_update or state.is_delete):
        return
    state.statement = state.statement.options(
        *_criteria(current_organisation(), _across.get(), tuple(_tenants(Tenant)))
    )


@lru_cache(maxsize=1024)
def _criteria(
    organisation: str, purpose: Purpose | Literal[""], tables: tuple[Any, ...]
) -> tuple[Any, ...]:
    """The same for each query of an organisation, and slower to make than to run most queries.

    Everything that decides it is in what it is called with, so one can't get another's.
    """
    return tuple(
        with_loader_criteria(cls, cls.of(organisation), include_aliases=True)
        for cls in tables
        if not _opened(cls, purpose)
    )


def _tenants(parent: type) -> Iterator[Any]:
    cls: Any
    for cls in parent.__subclasses__():
        if hasattr(cls, "__tablename__"):
            yield cls
        yield from _tenants(cls)


_SET = text(
    "SELECT set_config('app.organisation_id', :organisation, true), "
    "set_config('app.across', :across, true)"
)


def _values() -> dict[str, str]:
    return {"organisation": current_organisation(), "across": _across.get()}


@event.listens_for(TenantSession, "after_begin")
def _tell_the_database(_: Session, __: Any, connection: Any) -> None:
    """For this transaction only, so a connection that goes back to the pool carries nothing on."""
    if connection.dialect.name == "postgresql":
        connection.execute(_SET, _values())


async def enter(connection: AsyncConnection) -> None:
    """The same for a package that works on a connection of its own. Call it in a transaction."""
    if connection.dialect.name == "postgresql":
        await connection.execute(_SET, _values())
