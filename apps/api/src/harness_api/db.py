"""Tables, the engine and migrations."""

from __future__ import annotations

import asyncio
import sqlite3
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import asyncpg  # type: ignore[import-untyped]
import orjson
from alembic import command
from alembic.config import Config
from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    ColumnElement,
    Connection,
    Date,
    DateTime,
    Dialect,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
    event,
    false,
    func,
    make_url,
    or_,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError, SQLAlchemyError
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from harness_api.context import FIRST_ORGANISATION, OWNER
from harness_api.tenancy import Tenant, TenantSession, current_organisation

Sessions = async_sessionmaker[AsyncSession]

_MIGRATION_LOCK = 7_203_114
_BUSY_MS = 5000  # how long SQLite waits for another writer
NEWS = "outbox"
"""The PostgreSQL channel that says that the outbox has new rows."""
SWITCHED = "integrations"
"""The PostgreSQL channel that says that an integration was changed."""


class UtcDateTime(TypeDecorator[datetime]):
    """SQLite drops time zones, so store UTC and put the zone back on the way out."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        return None if value is None else value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _json(**options: Any) -> JSON:
    return JSON(**options).with_variant(JSONB(**options), "postgresql")


JsonColumn = _json()
OptionalJson = _json(none_as_null=True)
# SQLite only auto-increments a plain INTEGER primary key.
Sequence64 = BigInteger().with_variant(Integer(), "sqlite")
Amount = Numeric(20, 4)


class Base(DeclarativeBase):
    pass


def _owner() -> Mapped[str]:
    """``Caller.owner`` of whoever made the row. One without is the app owner's, never a user's."""
    return mapped_column(String(32), server_default=OWNER)


class ConversationRow(Tenant, Base):
    __tablename__ = "conversations"
    __table_args__ = (Index("ix_conversations_owner_updated", "owner_id", "updated_at"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    owner_id: Mapped[str] = _owner()
    title: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime)


class MessageRow(Tenant, Base):
    __tablename__ = "messages"
    __table_args__ = (Index("ix_messages_conversation_seq", "conversation_id", "seq"),)

    seq: Mapped[int] = mapped_column(Sequence64, primary_key=True, autoincrement=True)
    id: Mapped[str] = mapped_column(String(32), unique=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    tool_calls: Mapped[list[dict[str, Any]]] = mapped_column(JsonColumn)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)


class ChatAttachmentRow(Tenant, Base):
    """A file added to a question. It waits without a message until a question takes it."""

    __tablename__ = "chat_attachments"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(32), index=True)
    message_id: Mapped[str | None] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(200))
    media_type: Mapped[str] = mapped_column(String(40))
    size: Mapped[int]
    data: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)


class BacktestRow(Tenant, Base):
    __tablename__ = "backtest_runs"
    __table_args__ = (Index("ix_backtest_runs_owner_created", "owner_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    owner_id: Mapped[str] = _owner()
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    strategy: Mapped[str] = mapped_column(String(40))
    synthetic: Mapped[bool]
    metrics: Mapped[dict[str, Any]] = mapped_column(JsonColumn)
    report: Mapped[dict[str, Any]] = mapped_column(JsonColumn)


class PaperAccountRow(Tenant, Base):
    """The whole account as one JSON document.

    ``version`` goes up by one on every write, and a write only lands on the version it was
    computed from, so two processes can't overwrite each other's orders.
    """

    __tablename__ = "paper_accounts"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    version: Mapped[int]
    state: Mapped[dict[str, Any]] = mapped_column(JsonColumn)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime)


class AccountLeaseRow(Base):
    """Which ``core`` process may write an account. See ``harness_api.core.lease``."""

    __tablename__ = "account_leases"

    account_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    holder: Mapped[str] = mapped_column(String(128))
    fencing_token: Mapped[int] = mapped_column(BigInteger)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime)


class PaperOrderRow(Tenant, Base):
    """A queryable copy of each order, written in the same transaction as the account."""

    __tablename__ = "paper_orders"
    __table_args__ = (Index("ix_paper_orders_account_placed", "account_id", "placed_at"),)

    account_id: Mapped[str] = mapped_column(
        ForeignKey("paper_accounts.id", ondelete="CASCADE"), primary_key=True
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(40))
    side: Mapped[str] = mapped_column(String(8))
    quantity: Mapped[int]
    status: Mapped[str] = mapped_column(String(16))
    placed_at: Mapped[str] = mapped_column(String(40))
    detail: Mapped[dict[str, Any]] = mapped_column(JsonColumn)


class OrderDraftRow(Tenant, Base):
    """An order the chat prepared. Only a person's confirm turns it into an order, and only once."""

    __tablename__ = "order_drafts"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    owner_id: Mapped[str] = _owner()
    account_id: Mapped[str] = mapped_column(String(64))
    conversation_id: Mapped[str | None] = mapped_column(String(32), index=True)
    ticket: Mapped[dict[str, Any]] = mapped_column(JsonColumn)
    estimated_value: Mapped[Decimal] = mapped_column(Numeric(20, 2))
    estimated_charges: Mapped[Decimal] = mapped_column(Numeric(20, 2))
    status: Mapped[str] = mapped_column(String(16))  # OPEN, CONFIRMED or DISMISSED
    order: Mapped[dict[str, Any] | None] = mapped_column(OptionalJson)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime, index=True)


class DomainEventRow(Tenant, Base):
    """What happened to an account, in order. Rows are only ever added."""

    __tablename__ = "domain_events"
    __table_args__ = (Index("ix_domain_events_account_seq", "account_id", "seq"),)

    seq: Mapped[int] = mapped_column(Sequence64, primary_key=True, autoincrement=True)
    id: Mapped[str] = mapped_column(String(64), unique=True)
    account_id: Mapped[str] = mapped_column(String(64))
    account_version: Mapped[int]
    type: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(JsonColumn)
    trace_id: Mapped[str | None] = mapped_column(String(64))
    at: Mapped[datetime] = mapped_column(UtcDateTime)


class OutboxRow(Tenant, Base):
    """Events waiting for the relay. Written with the change, published after it commits."""

    __tablename__ = "outbox"
    __table_args__ = (Index("ix_outbox_published_seq", "published_at", "seq"),)

    seq: Mapped[int] = mapped_column(Sequence64, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(64), unique=True)
    type: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(JsonColumn)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    published_at: Mapped[datetime | None] = mapped_column(UtcDateTime)


class AuditRow(Tenant, Base):
    """See ``harness_api.audit``. The database refuses UPDATE and DELETE here."""

    __tablename__ = "audit_log"

    seq: Mapped[int] = mapped_column(Sequence64, primary_key=True, autoincrement=False)
    at: Mapped[datetime] = mapped_column(UtcDateTime, index=True)
    actor: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64))
    before: Mapped[str | None] = mapped_column(Text)
    after: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    limits_version: Mapped[int | None]
    code_version: Mapped[str] = mapped_column(String(64))
    trace_id: Mapped[str | None] = mapped_column(String(64))
    previous_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))
    target: Mapped[str | None] = mapped_column(String(64))  # an account, draft or session id
    # None is from before the organisations, and then the first one's.
    organisation_id: Mapped[str | None] = mapped_column(String(32))  # type: ignore[assignment]

    @classmethod
    def of(cls, organisation: str) -> ColumnElement[bool]:
        return func.coalesce(cls.organisation_id, FIRST_ORGANISATION) == organisation


class AuditHeadRow(Base):
    """One row: the newest audit number and hash. Updating it puts writers in line."""

    __tablename__ = "audit_head"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    seq: Mapped[int] = mapped_column(BigInteger)
    hash: Mapped[str] = mapped_column(String(64))


class OrganisationRow(Base):
    """A customer: the people, the paper account and the records that belong together."""

    __tablename__ = "organisations"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    slug: Mapped[str] = mapped_column(String(32), unique=True)  # in its sign-in address, /o/<slug>
    name: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    suspended_at: Mapped[datetime | None] = mapped_column(UtcDateTime)  # nobody there can sign in
    closed_at: Mapped[datetime | None] = mapped_column(UtcDateTime)  # suspended for good


class UserRow(Tenant, Base):
    """A person with a login of their own. Only the Argon2id hash of the password is kept."""

    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("organisation_id", "name", name="uq_users_organisation_name"),
        Index("uq_users_organisation_email", "organisation_id", "email", unique=True),
        CheckConstraint("role IN ('viewer', 'trader', 'admin')", name="ck_users_role"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(32))
    role: Mapped[str] = mapped_column(String(16))
    password_hash: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    password_set_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    must_change_password: Mapped[bool] = mapped_column(server_default=false())
    """Someone else chose the password, so it only opens the screen to choose another one."""
    disabled_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    last_login_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    totp_secret: Mapped[str | None] = mapped_column(String(255))  # see auth.two_step.Seal
    totp_enabled_at: Mapped[datetime | None] = mapped_column(UtcDateTime)  # none: not yet proved
    totp_last_step: Mapped[int | None] = mapped_column(BigInteger)  # a code works once
    operator: Mapped[bool] = mapped_column(server_default=false())
    """Runs the platform. Only someone in the first organisation can be one."""
    email: Mapped[str | None] = mapped_column(String(254))
    """In lower case. An admin vouches for it, or the company's provider or a link sent to it."""


class InvitationRow(Tenant, Base):
    """A link that lets one person in, see ``harness_api.auth.invitations``."""

    __tablename__ = "invitations"
    __table_args__ = (
        CheckConstraint("(role IS NULL) <> (user_id IS NULL)", name="ck_invitations_for"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    secret_hash: Mapped[str] = mapped_column(String(64), unique=True)
    role: Mapped[str | None] = mapped_column(String(16))  # of the new person
    user_id: Mapped[str | None] = mapped_column(String(32))  # or who gets a new password
    email: Mapped[str | None] = mapped_column(String(254))  # of the new person
    made_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime)
    used_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    withdrawn_at: Mapped[datetime | None] = mapped_column(UtcDateTime)


class RecoveryCodeRow(Base):
    """One of the codes that stand in for a lost phone. Only its hash is kept, and it works once."""

    __tablename__ = "recovery_codes"

    user_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    code_hash: Mapped[str] = mapped_column(String(64), primary_key=True)


class LoginStepRow(Base):
    """The password was right and the second step is still to come. This is not a session."""

    __tablename__ = "login_steps"

    id_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(32), index=True)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime)
    company: Mapped[bool] = mapped_column(server_default=false())  # as in LoginSessionRow
    proved_at: Mapped[datetime | None] = mapped_column(UtcDateTime)


class CompanyLoginRow(Tenant, Base):
    """An organisation's own sign-in provider, see ``harness_api.auth.company``."""

    __tablename__ = "company_login"
    __table_args__ = (
        CheckConstraint("new_role IN ('viewer', 'trader')", name="ck_company_login_new_role"),
    )

    organisation_id: Mapped[str] = mapped_column(
        String(32),
        primary_key=True,
        default=current_organisation,
        server_default=FIRST_ORGANISATION,
    )
    issuer: Mapped[str] = mapped_column(String(255))
    client_id: Mapped[str] = mapped_column(String(255))
    sealed_secret: Mapped[str | None] = mapped_column(Text)  # encrypted with TWO_STEP_SECRET
    label: Mapped[str] = mapped_column(String(40))  # on the button, "Sign in with <label>"
    domains: Mapped[list[str]] = mapped_column(JSON)  # of the addresses that may sign in; [] is any
    new_role: Mapped[str | None] = mapped_column(String(16))  # none: only who has an account here
    enabled: Mapped[bool] = mapped_column()
    changed_at: Mapped[datetime] = mapped_column(UtcDateTime)


class CompanyIdentityRow(Tenant, Base):
    """Who a person is at the provider. Addresses can go to somebody else there, a subject can't."""

    __tablename__ = "company_identities"

    organisation_id: Mapped[str] = mapped_column(
        String(32),
        primary_key=True,
        default=current_organisation,
        server_default=FIRST_ORGANISATION,
    )
    issuer: Mapped[str] = mapped_column(String(255), primary_key=True)
    subject: Mapped[str] = mapped_column(String(255), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), unique=True
    )
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)


class CompanyLoginStepRow(Tenant, Base):
    """Somebody is at the provider now. Only a hash of the ticket in their browser is kept."""

    __tablename__ = "company_login_steps"

    id_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    issuer: Mapped[str] = mapped_column(String(255))  # as they were at the start
    client_id: Mapped[str] = mapped_column(String(255))
    again: Mapped[bool] = mapped_column()  # to prove who they are, for what needs a recent sign-in
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime)


class LayoutRow(Tenant, Base):
    """A saved screen layout. ``owner`` is a user's id, or empty for the owner's own login."""

    __tablename__ = "layouts"

    owner: Mapped[str] = mapped_column(String(32), primary_key=True)
    name_key: Mapped[str] = mapped_column(String(200), primary_key=True)  # in lower case
    layout: Mapped[dict[str, Any]] = mapped_column(JsonColumn)  # harness_api.schemas.Layout
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime)


class AiUsageRow(Tenant, Base):
    """One call of an AI model. ``reserved`` holds its likely cost until the real one is known."""

    __tablename__ = "ai_usage"
    __table_args__ = (
        Index("ix_ai_usage_feature_created", "organisation_id", "feature", "created_at"),
        Index("ix_ai_usage_created", "organisation_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    owner_id: Mapped[str] = _owner()
    feature: Mapped[str] = mapped_column(String(16))
    model: Mapped[str] = mapped_column(String(80))
    state: Mapped[str] = mapped_column(String(16))  # reserved, done or failed
    input_tokens: Mapped[int] = mapped_column(BigInteger)
    output_tokens: Mapped[int] = mapped_column(BigInteger)
    cost_micros: Mapped[int] = mapped_column(BigInteger)  # millionths of a US dollar
    trace_id: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)


class IntegrationRow(Base):
    """What an operator chose for one integration, for everyone. Without a row, ``.env`` decides."""

    __tablename__ = "integrations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    enabled: Mapped[bool]
    settings: Mapped[dict[str, Any]] = mapped_column(JsonColumn)  # never a secret
    revision: Mapped[int]  # goes up by one on every change
    updated_by: Mapped[str] = mapped_column(String(128))
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime)


class IntegrationStatusRow(Base):
    """How one integration is in one running process. An old row is from a process that ended."""

    __tablename__ = "integration_status"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    process: Mapped[str] = mapped_column(String(16), primary_key=True)
    instance: Mapped[str] = mapped_column(String(128), primary_key=True)
    revision: Mapped[int]  # of the integration, as this process has it
    state: Mapped[str] = mapped_column(String(16))
    detail: Mapped[str] = mapped_column(Text)
    checked_at: Mapped[datetime] = mapped_column(UtcDateTime)


class WatchlistRow(Tenant, Base):
    """The stocks a person watches, in their order. ``owner`` is as in ``LayoutRow``."""

    __tablename__ = "watchlists"

    owner: Mapped[str] = mapped_column(String(32), primary_key=True)
    symbols: Mapped[list[str]] = mapped_column(JsonColumn)
    version: Mapped[int]  # one more with every change, so a computer can't undo another's
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime)


class WorkspaceRow(Tenant, Base):
    """How a person arranged the workspace. ``owner`` is as in ``LayoutRow``."""

    __tablename__ = "workspaces"

    owner: Mapped[str] = mapped_column(String(32), primary_key=True)
    workspace: Mapped[dict[str, Any]] = mapped_column(JsonColumn)  # harness_api.schemas.Workspace
    version: Mapped[int]  # as in ``WatchlistRow``
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime)


class AssistantSettingsRow(Tenant, Base):
    """What a person wants of the assistant. ``owner`` is as in ``LayoutRow``."""

    __tablename__ = "assistant_settings"

    owner: Mapped[str] = mapped_column(String(32), primary_key=True)
    settings: Mapped[dict[str, Any]] = mapped_column(JsonColumn)  # schemas.AssistantSettings
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime)


class AssistantSkillRow(Tenant, Base):
    """A named note for the assistant. ``owner`` is as in ``LayoutRow``."""

    __tablename__ = "assistant_skills"
    __table_args__ = (UniqueConstraint("organisation_id", "owner", "name"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    owner: Mapped[str] = mapped_column(String(32), index=True)
    name: Mapped[str] = mapped_column(String(60))
    description: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime)


class AssistantMemoryRow(Tenant, Base):
    """A fact a person kept for the assistant. ``owner`` is as in ``LayoutRow``."""

    __tablename__ = "assistant_memory"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    owner: Mapped[str] = mapped_column(String(32), index=True)
    fact: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)


class GuideRow(Tenant, Base):
    """Someone who closed the first-steps guide. ``owner`` is as in ``LayoutRow``."""

    __tablename__ = "guides"

    owner: Mapped[str] = mapped_column(String(32), primary_key=True)
    hidden_at: Mapped[datetime] = mapped_column(UtcDateTime)


def _organisation_key() -> Mapped[str]:
    """``Tenant``'s column, for a table with a row for each organisation."""
    return mapped_column(String(32), primary_key=True, server_default=FIRST_ORGANISATION)


class SubscriptionRow(Tenant, Base):
    """Which plan a customer has. See ``harness_api.billing``."""

    __tablename__ = "subscriptions"

    organisation_id: Mapped[str] = _organisation_key()
    plan: Mapped[str] = mapped_column(String(32))
    started_at: Mapped[datetime] = mapped_column(UtcDateTime)
    trial_ends_at: Mapped[datetime | None] = mapped_column(UtcDateTime)


class UsageRow(Tenant, Base):
    """What a customer used in a month. A count of its own, so deleting a chat frees nothing."""

    __tablename__ = "usage_counts"

    organisation_id: Mapped[str] = _organisation_key()
    meter: Mapped[str] = mapped_column(String(32), primary_key=True)
    month: Mapped[date] = mapped_column(Date, primary_key=True)  # its first day, in India
    used: Mapped[int] = mapped_column(BigInteger)


class CustomerLimitRow(Tenant, Base):
    """A limit that an operator set for one customer. It counts in place of the plan's."""

    __tablename__ = "customer_limits"

    organisation_id: Mapped[str] = _organisation_key()
    meter: Mapped[str] = mapped_column(String(32), primary_key=True)
    most: Mapped[int | None] = mapped_column(BigInteger)  # empty: no limit


class AlertTargetRow(Tenant, Base):
    """Where a customer's alerts go besides the inbox. See ``harness_api.alert_targets``."""

    __tablename__ = "alert_targets"

    organisation_id: Mapped[str] = _organisation_key()
    channel: Mapped[str] = mapped_column(String(16), primary_key=True)
    enabled: Mapped[bool] = mapped_column()
    shown: Mapped[str] = mapped_column(String(320))  # what an admin may read of it
    sealed: Mapped[str] = mapped_column(Text)  # all of it, with its secrets, encrypted
    code_hash: Mapped[str | None] = mapped_column(String(64))  # set until the address is confirmed
    changed_at: Mapped[datetime] = mapped_column(UtcDateTime)


class AlertChoiceRow(Tenant, Base):
    """Which alerts a person wants, see ``personal_alerts``. ``owner`` is the id of a user."""

    __tablename__ = "personal_alerts"

    owner: Mapped[str] = mapped_column(String(32), primary_key=True)
    choices: Mapped[dict[str, Any]] = mapped_column(JsonColumn)  # kind: {"in_app", "email"}
    time_zone: Mapped[str] = mapped_column(String(64))
    quiet_from: Mapped[str | None] = mapped_column(String(5))  # 22:00, there
    quiet_until: Mapped[str | None] = mapped_column(String(5))
    confirmed_email: Mapped[str | None] = mapped_column(String(254))
    code_hash: Mapped[str | None] = mapped_column(String(64))
    code_until: Mapped[datetime | None] = mapped_column(UtcDateTime)
    inbox_seen: Mapped[int] = mapped_column(BigInteger)  # looked at for e-mail up to here
    stops_seen_at: Mapped[datetime] = mapped_column(UtcDateTime)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime)


class AlertMailRow(Tenant, Base):
    """An alert on its way to a person's mailbox. It is deleted once it was sent."""

    __tablename__ = "personal_alert_mail"

    owner: Mapped[str] = mapped_column(String(32), primary_key=True)
    source: Mapped[str] = mapped_column(String(64), primary_key=True)  # so it is queued once
    kind: Mapped[str] = mapped_column(String(16))
    title: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    at: Mapped[datetime] = mapped_column(UtcDateTime)
    held: Mapped[bool] = mapped_column()  # it waited for the end of the quiet hours
    attempts: Mapped[int] = mapped_column()
    next_at: Mapped[datetime] = mapped_column(UtcDateTime)


# The alerts and forecast tracking of ``packages/monitoring``, on PostgreSQL. With SQLite that
# package keeps them in a file of its own, and these tables stay empty. It has its own SQL, which
# finds these tables under its own names in the schema ``alerts`` (migration 0095), and it counts
# time in microseconds since 1970 UTC, in the columns that end in ``_us``.


def _alert_key(length: int) -> Mapped[str]:
    return mapped_column(String(length), primary_key=True)


def _alert_seq() -> Mapped[int]:
    """Counted for each organisation by a trigger, without gaps."""
    return mapped_column(BigInteger, primary_key=True, autoincrement=False)


def _order_of_arrival() -> Mapped[int]:
    return mapped_column(BigInteger, Identity())


def _of_the_same(column: str, parent: str) -> ForeignKeyConstraint:
    """A row can only point at a row of its own organisation."""
    return ForeignKeyConstraint(
        ["organisation_id", column], [f"{parent}.organisation_id", f"{parent}.{column}"]
    )


class AlertRuleRow(Tenant, Base):
    __tablename__ = "alert_rules"
    __table_args__ = (Index("ix_alert_rules_status", "organisation_id", "status"),)

    organisation_id: Mapped[str] = _organisation_key()
    rule_id: Mapped[str] = _alert_key(64)
    revision: Mapped[int]
    status: Mapped[str] = mapped_column(String(16))  # active, paused, done or archived
    spec: Mapped[str] = mapped_column(Text)
    created_us: Mapped[int] = mapped_column(BigInteger)
    updated_us: Mapped[int] = mapped_column(BigInteger)
    seq: Mapped[int] = _order_of_arrival()


class AlertStateRow(Tenant, Base):
    """Whether a rule is armed, and how often it fired."""

    __tablename__ = "alert_states"
    __table_args__ = (_of_the_same("rule_id", "alert_rules"),)

    organisation_id: Mapped[str] = _organisation_key()
    rule_id: Mapped[str] = _alert_key(64)
    is_sample: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    revision: Mapped[int]
    armed: Mapped[int]
    episode: Mapped[int]
    last_fired_us: Mapped[int | None] = mapped_column(BigInteger)
    changed_us: Mapped[int | None] = mapped_column(BigInteger)


class AlertFiringRow(Tenant, Base):
    __tablename__ = "alert_firings"
    __table_args__ = (
        _of_the_same("rule_id", "alert_rules"),
        UniqueConstraint("organisation_id", "dedupe_key", name="uq_alert_firings_dedupe_key"),
        Index("ix_alert_firings_rule", "organisation_id", "rule_id", "seq"),
    )

    organisation_id: Mapped[str] = _organisation_key()
    firing_id: Mapped[str] = _alert_key(64)
    dedupe_key: Mapped[str] = mapped_column(Text)
    rule_id: Mapped[str] = mapped_column(String(64))
    instrument_id: Mapped[str | None] = mapped_column(Text)
    fired_us: Mapped[int] = mapped_column(BigInteger)
    market_us: Mapped[int] = mapped_column(BigInteger)
    is_sample: Mapped[int]
    title: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    detail: Mapped[str] = mapped_column(Text)
    seq: Mapped[int] = _order_of_arrival()


class AlertBarRow(Tenant, Base):
    """The closed bars that the indicators of this organisation's alerts start from."""

    __tablename__ = "alert_bars"

    organisation_id: Mapped[str] = _organisation_key()
    instrument_id: Mapped[str] = _alert_key(64)
    interval: Mapped[str] = _alert_key(8)
    is_sample: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    start_us: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    close: Mapped[str] = mapped_column(String(40))
    volume: Mapped[int | None] = mapped_column(BigInteger)


class AlertSeenEventRow(Tenant, Base):
    """News and filings that this organisation's alerts already had. An empty id says when a source
    was first read."""

    __tablename__ = "alert_seen_events"

    organisation_id: Mapped[str] = _organisation_key()
    source: Mapped[str] = _alert_key(32)
    event_id: Mapped[str] = _alert_key(64)
    seen_us: Mapped[int] = mapped_column(BigInteger)


class AlertMessageRow(Tenant, Base):
    """A message, saved in the transaction of what caused it and sent afterwards."""

    __tablename__ = "alert_messages"
    __table_args__ = (
        UniqueConstraint("organisation_id", "dedupe_key", name="uq_alert_messages_dedupe_key"),
    )

    organisation_id: Mapped[str] = _organisation_key()
    notification_id: Mapped[str] = _alert_key(64)
    dedupe_key: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(String(16))
    instrument_id: Mapped[str | None] = mapped_column(Text)
    ref_id: Mapped[str | None] = mapped_column(Text)
    is_sample: Mapped[int]
    created_us: Mapped[int] = mapped_column(BigInteger)


class AlertDeliveryRow(Tenant, Base):
    """One message on its way to one channel."""

    __tablename__ = "alert_deliveries"
    __table_args__ = (
        _of_the_same("notification_id", "alert_messages"),
        Index("ix_alert_deliveries_due", "organisation_id", "status", "next_attempt_us"),
    )

    organisation_id: Mapped[str] = _organisation_key()
    notification_id: Mapped[str] = _alert_key(64)
    channel: Mapped[str] = _alert_key(32)
    status: Mapped[str] = mapped_column(String(16))  # pending, sending, sent, skipped or dead
    attempts: Mapped[int] = mapped_column(server_default="0")
    next_attempt_us: Mapped[int] = mapped_column(BigInteger)
    lease_until_us: Mapped[int | None] = mapped_column(BigInteger)
    last_error: Mapped[str | None] = mapped_column(Text)
    updated_us: Mapped[int] = mapped_column(BigInteger)
    seq: Mapped[int] = _order_of_arrival()


class AlertInboxRow(Tenant, Base):
    """A message in the app, and when it was read."""

    __tablename__ = "alert_inbox"
    __table_args__ = (
        _of_the_same("notification_id", "alert_messages"),
        UniqueConstraint("organisation_id", "notification_id", name="uq_alert_inbox_message"),
    )

    organisation_id: Mapped[str] = _organisation_key()
    seq: Mapped[int] = _alert_seq()
    notification_id: Mapped[str] = mapped_column(String(64))
    delivered_us: Mapped[int] = mapped_column(BigInteger)
    read_us: Mapped[int | None] = mapped_column(BigInteger)


class AlertForecastRow(Tenant, Base):
    """This organisation's copy of a forecast that its alerts watch. Rows are only ever added."""

    __tablename__ = "alert_forecasts"
    __table_args__ = (
        UniqueConstraint("organisation_id", "forecast_id", name="uq_alert_forecasts_forecast"),
        Index("ix_alert_forecasts_target", "organisation_id", "target_day"),
    )

    organisation_id: Mapped[str] = _organisation_key()
    seq: Mapped[int] = _alert_seq()
    forecast_id: Mapped[str] = mapped_column(Text)
    instrument_id: Mapped[str] = mapped_column(Text)
    model_version: Mapped[str] = mapped_column(Text)
    decision: Mapped[str] = mapped_column(String(16))
    made_us: Mapped[int] = mapped_column(BigInteger)
    recorded_us: Mapped[int] = mapped_column(BigInteger)
    base_day: Mapped[str] = mapped_column(String(10))
    target_day: Mapped[str] = mapped_column(String(10))
    late: Mapped[int]
    is_sample: Mapped[int]
    payload: Mapped[str] = mapped_column(Text)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))


class AlertOutcomeRow(Tenant, Base):
    """What became of such a forecast. Rows are only ever added."""

    __tablename__ = "alert_outcomes"
    __table_args__ = (
        _of_the_same("forecast_id", "alert_forecasts"),
        UniqueConstraint(
            "organisation_id", "forecast_id", "revision", name="uq_alert_outcomes_revision"
        ),
    )

    organisation_id: Mapped[str] = _organisation_key()
    seq: Mapped[int] = _alert_seq()
    forecast_id: Mapped[str] = mapped_column(Text)
    revision: Mapped[int]
    status: Mapped[str] = mapped_column(String(16))
    evaluated_us: Mapped[int] = mapped_column(BigInteger)
    payload: Mapped[str] = mapped_column(Text)


class AlertThesisRow(Tenant, Base):
    """The price moved against the reason behind a forecast. Rows are only ever added."""

    __tablename__ = "alert_thesis_events"
    __table_args__ = (
        _of_the_same("forecast_id", "alert_forecasts"),
        UniqueConstraint("organisation_id", "dedupe_key", name="uq_alert_thesis_dedupe_key"),
        Index("ix_alert_thesis_forecast", "organisation_id", "forecast_id", "seq"),
    )

    organisation_id: Mapped[str] = _organisation_key()
    seq: Mapped[int] = _alert_seq()
    dedupe_key: Mapped[str] = mapped_column(Text)
    forecast_id: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16))
    at_us: Mapped[int] = mapped_column(BigInteger)
    recorded_us: Mapped[int] = mapped_column(BigInteger)
    reason: Mapped[str] = mapped_column(Text)
    detail: Mapped[str] = mapped_column(Text)


class AlertModelStateRow(Tenant, Base):
    __tablename__ = "alert_model_states"
    __table_args__ = (
        Index(
            "ix_alert_model_states_model",
            *("organisation_id", "model_version", "horizon_sessions", "is_sample", "seq"),
        ),
    )

    organisation_id: Mapped[str] = _organisation_key()
    seq: Mapped[int] = _alert_seq()
    model_version: Mapped[str] = mapped_column(Text)
    horizon_sessions: Mapped[int]
    is_sample: Mapped[int]
    state: Mapped[str] = mapped_column(String(16))
    at_us: Mapped[int] = mapped_column(BigInteger)
    actor: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    measures: Mapped[str] = mapped_column(Text)


class AlertAuditRow(Tenant, Base):
    """Who changed an alert, each organisation in a chain of hashes of its own."""

    __tablename__ = "alert_audit"
    __table_args__ = (Index("ix_alert_audit_object", "organisation_id", "object_id", "seq"),)

    organisation_id: Mapped[str] = _organisation_key()
    seq: Mapped[int] = _alert_seq()
    at_us: Mapped[int] = mapped_column(BigInteger)
    actor: Mapped[str] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text)
    object_id: Mapped[str] = mapped_column(Text)
    detail: Mapped[str] = mapped_column(Text)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))


class AlertNumberRow(Tenant, Base):
    """The highest ``seq`` given out, so that rows missing at the end of a table show."""

    __tablename__ = "alert_numbers"

    organisation_id: Mapped[str] = _organisation_key()
    kind: Mapped[str] = _alert_key(32)
    last: Mapped[int] = mapped_column(BigInteger)


class AlertLeaseRow(Tenant, Base):
    """Which process checks and sends this organisation's alerts. See ``alert_storage``."""

    __tablename__ = "alert_leases"

    organisation_id: Mapped[str] = _organisation_key()
    holder: Mapped[str] = mapped_column(String(200))
    token: Mapped[int] = mapped_column(BigInteger)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime)


class AlertMoveRow(Tenant, Base):
    """The file with this organisation's alerts was copied into these tables."""

    __tablename__ = "alert_moves"

    organisation_id: Mapped[str] = _organisation_key()
    moved_at: Mapped[datetime] = mapped_column(UtcDateTime)


class BrokerConnectionRow(Tenant, Base):
    """A person's link to their broker. See ``harness_api.broker_connections``."""

    __tablename__ = "broker_connections"

    organisation_id: Mapped[str] = _organisation_key()
    owner_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    broker: Mapped[str] = mapped_column(String(32), primary_key=True)
    state_hash: Mapped[str | None] = mapped_column(String(64))  # of a login that is under way
    state_until: Mapped[datetime | None] = mapped_column(UtcDateTime)
    account_label: Mapped[str | None] = mapped_column(String(64))
    sealed: Mapped[str | None] = mapped_column(Text)  # the broker's token, encrypted
    expires_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    connected_at: Mapped[datetime | None] = mapped_column(UtcDateTime)


class McpKeyRow(Tenant, Base):
    """A key with which a person's own AI assistant reads this app. See ``harness_api.mcp_keys``."""

    __tablename__ = "mcp_keys"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    owner_id: Mapped[str] = mapped_column(String(32))
    user_id: Mapped[str | None] = mapped_column(String(32))  # none for the owner's password
    name: Mapped[str] = mapped_column(String(60))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime)
    last_used_at: Mapped[datetime | None] = mapped_column(UtcDateTime)


class GoalRow(Tenant, Base):
    """What a person wants looked at each day or week. See ``harness_api.goals``."""

    __tablename__ = "goals"
    __table_args__ = (Index("ix_goals_owner", "owner_id"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(32))
    user_id: Mapped[str | None] = mapped_column(String(32))  # none for the owner's password
    text: Mapped[str] = mapped_column(Text)
    at: Mapped[str] = mapped_column(String(5))  # 18:00, in India
    weekday: Mapped[int | None] = mapped_column(Integer)  # 0 is Monday; only for one day
    weekdays: Mapped[str | None] = mapped_column(String(7))  # "024"; none: see weekday
    ends_on: Mapped[date] = mapped_column(Date)  # the last day it may run
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    active_since: Mapped[datetime] = mapped_column(UtcDateTime)  # made, or taken up again
    paused_at: Mapped[datetime | None] = mapped_column(UtcDateTime)


class GoalRunRow(Tenant, Base):
    """One run of a goal, with the report that came of it."""

    __tablename__ = "goal_runs"
    __table_args__ = (Index("ix_goal_runs_goal_created", "goal_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    goal_id: Mapped[str] = mapped_column(ForeignKey("goals.id", ondelete="CASCADE"))
    scheduled: Mapped[bool]  # or somebody pressed "Run now"
    status: Mapped[str] = mapped_column(String(16))  # waiting, running, done or failed
    report: Mapped[str] = mapped_column(Text)
    tool_calls: Mapped[list[dict[str, Any]]] = mapped_column(JsonColumn)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    started_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UtcDateTime)


class LoginSessionRow(Tenant, Base):
    __tablename__ = "login_sessions"

    id_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str | None] = mapped_column(String(32))  # none: signed in as the owner
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    last_seen_at: Mapped[datetime] = mapped_column(UtcDateTime)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime, index=True)
    # Shown to the person in the list of their own sessions, and used for nothing else.
    client: Mapped[str | None] = mapped_column(String(64))
    agent: Mapped[str | None] = mapped_column(String(200))
    company: Mapped[bool] = mapped_column(server_default=false())
    """Opened by the company's provider, and not with a password here."""
    proved_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    """For such a session: when the provider says they proved who they are, if it says so."""


class LoginAttemptRow(Base):
    __tablename__ = "login_attempts"
    __table_args__ = (
        Index("ix_login_attempts_client_at", "client", "at"),
        Index("ix_login_attempts_name_hash", "name_hash"),
    )

    id: Mapped[int] = mapped_column(Sequence64, primary_key=True, autoincrement=True)
    client: Mapped[str] = mapped_column(String(64))
    at: Mapped[datetime] = mapped_column(UtcDateTime)
    # Which name was tried, whether or not it exists. A hash, since people type a password there.
    name_hash: Mapped[str | None] = mapped_column(String(64))
    # Where it was tried, so that an attack on one customer doesn't lock out the others.
    organisation_id: Mapped[str] = mapped_column(String(32), server_default=FIRST_ORGANISATION)


# The order core. ``harness_core`` writes these and the other roles only read them (migration 0006).
# ``harness_api.core.repository`` fills them from the events of the ``paper_accounts`` document, in
# the transaction that saves it.


class AccountRow(Tenant, Base):
    __tablename__ = "accounts"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    version: Mapped[int] = mapped_column(server_default="0")
    """The ``paper_accounts.version`` that the rows below match."""


class OrderRow(Tenant, Base):
    """The newest state of an order. How it got there is in ``order_events``."""

    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint("account_id", "idempotency_key", name="uq_orders_account_idempotency_key"),
        CheckConstraint("quantity > 0", name="ck_orders_quantity"),
        Index("ix_orders_account_created", "account_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    idempotency_key: Mapped[str] = mapped_column(String(64))
    instrument_id: Mapped[str] = mapped_column(String(40))
    side: Mapped[str] = mapped_column(String(8))
    order_type: Mapped[str] = mapped_column(String(8))
    quantity: Mapped[int] = mapped_column(BigInteger)
    limit_price: Mapped[Decimal | None] = mapped_column(Amount)
    trigger_price: Mapped[Decimal | None] = mapped_column(Amount)
    state: Mapped[str] = mapped_column(String(20))  # harness.orders.OrderState
    filled_quantity: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime)


class OrderEventRow(Tenant, Base):
    """Every step of an order, numbered. The database refuses UPDATE and DELETE here."""

    __tablename__ = "order_events"

    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"), primary_key=True)
    sequence: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    event_id: Mapped[str] = mapped_column(String(64), unique=True)
    type: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(JsonColumn)
    trace_id: Mapped[str | None] = mapped_column(String(64))
    at: Mapped[datetime] = mapped_column(UtcDateTime)


class FillRow(Tenant, Base):
    """One execution. The database refuses UPDATE and DELETE here."""

    __tablename__ = "fills"
    __table_args__ = (CheckConstraint("quantity > 0", name="ck_fills_quantity"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"), index=True)
    quantity: Mapped[int] = mapped_column(BigInteger)
    price: Mapped[Decimal] = mapped_column(Amount)
    charges: Mapped[Decimal] = mapped_column(Amount)
    at: Mapped[datetime] = mapped_column(UtcDateTime)


class LedgerEntryRow(Tenant, Base):
    """See ``harness.ledger.Entry``. The database refuses UPDATE and DELETE here."""

    __tablename__ = "ledger_entries"
    __table_args__ = (
        UniqueConstraint("account_id", "sequence", name="uq_ledger_entries_account_sequence"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    sequence: Mapped[int] = mapped_column(BigInteger)
    kind: Mapped[str] = mapped_column(String(16))
    session: Mapped[date] = mapped_column(Date)  # the trading day it belongs to
    fill_id: Mapped[str | None] = mapped_column(ForeignKey("fills.id"), unique=True)
    instrument_id: Mapped[str | None] = mapped_column(String(40))  # with shares, for a SPLIT
    shares: Mapped[int] = mapped_column(BigInteger)
    operator: Mapped[str | None] = mapped_column(String(64))
    reason: Mapped[str | None] = mapped_column(Text)
    at: Mapped[datetime] = mapped_column(UtcDateTime)


class LedgerLineRow(Tenant, Base):
    """One posting: a debit is positive. The lines of an entry sum to zero.

    The database refuses UPDATE and DELETE here.
    """

    __tablename__ = "ledger_lines"

    entry_id: Mapped[str] = mapped_column(ForeignKey("ledger_entries.id"), primary_key=True)
    ledger_account: Mapped[str] = mapped_column(String(64), primary_key=True)
    amount: Mapped[Decimal] = mapped_column(Amount)


class PositionRow(Tenant, Base):
    """What an account holds now, at cost. It can be rebuilt from the ledger."""

    __tablename__ = "positions"

    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), primary_key=True)
    instrument_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    quantity: Mapped[int] = mapped_column(BigInteger)
    cost: Mapped[Decimal] = mapped_column(Amount)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime)


class RiskLimitsRow(Tenant, Base):
    """Each version of an account's limits, as ``harness.risk.RiskLimits``. A change adds a row."""

    __tablename__ = "risk_limits"

    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), primary_key=True)
    version: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    limits: Mapped[dict[str, Any]] = mapped_column(JsonColumn)
    set_by: Mapped[str] = mapped_column(String(64))
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)


class ProcessedEventRow(Base):
    """Events a consumer has handled. Insert here in the same transaction as the work."""

    __tablename__ = "processed_events"

    consumer: Mapped[str] = mapped_column(String(64), primary_key=True)
    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    processed_at: Mapped[datetime] = mapped_column(UtcDateTime)


class JobRow(Tenant, Base):
    """Background work, see ``harness_api.worker.queue``.

    The id comes from who asks, so asking twice makes one job.
    """

    __tablename__ = "jobs"
    __table_args__ = (
        Index("ix_jobs_status_run_after", "status", "run_after"),
        Index("ix_jobs_updated_at", "updated_at"),
    )

    # None is the platform's own work, on data that everyone sees.
    organisation_id: Mapped[str | None] = mapped_column(  # type: ignore[assignment]  # wider
        String(32), server_default=FIRST_ORGANISATION
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(JsonColumn)
    status: Mapped[str] = mapped_column(String(16))  # harness_api.worker.queue.JobStatus
    attempts: Mapped[int]
    progress: Mapped[dict[str, Any]] = mapped_column(JsonColumn, server_default="{}")
    cancel_requested: Mapped[bool] = mapped_column(server_default=false())
    run_after: Mapped[datetime] = mapped_column(UtcDateTime)
    owner: Mapped[str | None] = mapped_column(String(200))
    lease_until: Mapped[datetime | None] = mapped_column(UtcDateTime)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime)

    @classmethod
    def of(cls, organisation: str) -> ColumnElement[bool]:
        return or_(cls.organisation_id == organisation, cls.organisation_id.is_(None))


class BackupRunRow(Base):
    """A base backup that was finished. ``infra/backup/take.sh`` writes it."""

    __tablename__ = "backup_runs"

    stamp: Mapped[str] = mapped_column(String(32), primary_key=True)  # the name of its folder
    finished_at: Mapped[datetime] = mapped_column(UtcDateTime)
    size_bytes: Mapped[int] = mapped_column(BigInteger)


class DailyPriceDayRow(Base):
    """What one source gave for one trading day. See ``harness_api.data_status``."""

    __tablename__ = "daily_price_days"

    source: Mapped[str] = mapped_column(String(16), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    status: Mapped[str] = mapped_column(String(16))  # ok, missing or failed
    rows: Mapped[int]
    rejected_rows: Mapped[int]
    rejected: Mapped[list[dict[str, Any]]] = mapped_column(JsonColumn)  # the first of them
    sha256: Mapped[str | None] = mapped_column(String(64))
    error: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime)


class ListingRow(Base):
    """One share on one exchange, as its lists name it. The same for everyone, and never deleted."""

    __tablename__ = "listings"
    __table_args__ = (
        UniqueConstraint("exchange", "isin", name="uq_listings_isin"),
        Index("ix_listings_symbol", "symbol"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # ours: a split changes the ISIN
    exchange: Mapped[str] = mapped_column(String(3))
    symbol: Mapped[str] = mapped_column(String(40))  # as the app writes it: INFY, BSE:INFY
    ticker: Mapped[str] = mapped_column(String(32))
    scrip_code: Mapped[str | None] = mapped_column(String(16))  # BSE only
    isin: Mapped[str] = mapped_column(String(12))
    name: Mapped[str] = mapped_column(String(200))
    series: Mapped[str] = mapped_column(String(8))
    board: Mapped[str] = mapped_column(String(4))  # main or sme
    status: Mapped[str] = mapped_column(String(8))  # listed or delisted
    first_seen: Mapped[date] = mapped_column(Date)
    last_seen: Mapped[date] = mapped_column(Date)
    missed_syncs: Mapped[int]
    old_tickers: Mapped[list[str]] = mapped_column(JsonColumn)
    source: Mapped[str] = mapped_column(String(32))


class ListingSyncRow(Base):
    """One exchange's list, taken in or refused."""

    __tablename__ = "listing_syncs"

    id: Mapped[int] = mapped_column(Sequence64, primary_key=True)
    at: Mapped[datetime] = mapped_column(UtcDateTime)
    exchange: Mapped[str] = mapped_column(String(3))
    source: Mapped[str] = mapped_column(String(32))
    file_date: Mapped[date] = mapped_column(Date)
    counts: Mapped[dict[str, Any]] = mapped_column(JsonColumn)
    result: Mapped[str] = mapped_column(String(8))  # ok or refused
    detail: Mapped[str] = mapped_column(Text)


class WorldEventRow(Base):
    """A news story or world event as it was when this app first had it, see ``world_events``."""

    __tablename__ = "world_events"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(Text)  # untrusted, like source and url
    category: Mapped[str] = mapped_column(String(16))
    severity: Mapped[str] = mapped_column(String(16))
    country: Mapped[str | None] = mapped_column(String(2))
    source: Mapped[str] = mapped_column(String(80))
    url: Mapped[str | None] = mapped_column(Text)
    occurred_at: Mapped[datetime | None] = mapped_column(UtcDateTime)  # what the source says
    available_at: Mapped[datetime] = mapped_column(UtcDateTime)  # when this app first had it
    # occurred_at, or available_at when that is missing or later than it. Lists go by this.
    listed_at: Mapped[datetime] = mapped_column(UtcDateTime, index=True)
    linked_at: Mapped[datetime | None] = mapped_column(UtcDateTime, index=True)


class WorldEventImpactRow(Base):
    """A stock that an event bears on, and why. From ``harness_research.mapping``."""

    __tablename__ = "world_event_impacts"

    event_id: Mapped[str] = mapped_column(
        ForeignKey("world_events.id", ondelete="CASCADE"), primary_key=True
    )
    symbol: Mapped[str] = mapped_column(String(40), primary_key=True, index=True)
    rule_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    sector: Mapped[str] = mapped_column(String(80), index=True)
    direction: Mapped[str] = mapped_column(String(8))  # up, down or unclear
    strength: Mapped[str] = mapped_column(String(8))
    reason: Mapped[str] = mapped_column(Text)  # may quote words of the title
    source_url: Mapped[str | None] = mapped_column(Text)  # where the rule comes from


class MacroValueRow(Base):
    """What a macro series said for a day, once for each value we had. See ``openbb.store``."""

    __tablename__ = "macro_values"

    series_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    known_at: Mapped[datetime] = mapped_column(UtcDateTime, primary_key=True)
    value: Mapped[float] = mapped_column(Numeric(20, 4, asdecimal=False))


class ModelRow(Base):
    """What a trained model is and what it is used for, see ``harness_api.forecasts.Models``.

    Only the stage columns change after the row is written.
    """

    __tablename__ = "models"
    __table_args__ = (
        CheckConstraint("stage <> 'active' OR approved", name="ck_models_active_is_approved"),
        Index(
            "uq_models_one_active",
            "spec",
            "is_sample",
            unique=True,
            postgresql_where=text("stage = 'active'"),
            sqlite_where=text("stage = 'active'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    artifact_hash: Mapped[str] = mapped_column(String(64))
    spec: Mapped[str] = mapped_column(String(40))  # harness_prediction.ForecastSpec.key
    horizon: Mapped[int]
    is_sample: Mapped[bool]
    feature_version: Mapped[str] = mapped_column(String(64))
    data_version: Mapped[str] = mapped_column(String(64))
    code_version: Mapped[str] = mapped_column(String(64))
    train_start: Mapped[date] = mapped_column(Date)
    train_end: Mapped[date] = mapped_column(Date)
    scores: Mapped[dict[str, Any]] = mapped_column(JsonColumn)
    # The whole card with its test report, so that the API needs no model folder. Empty in rows from
    # before migration 0083. Large, so it is read only when asked for.
    card: Mapped[dict[str, Any] | None] = mapped_column(JsonColumn, deferred=True)
    approved: Mapped[bool]
    created_at: Mapped[datetime] = mapped_column(UtcDateTime)
    stage: Mapped[str] = mapped_column(String(16))  # harness_api.forecasts.Stage
    stage_by: Mapped[str] = mapped_column(String(64))
    stage_reason: Mapped[str] = mapped_column(Text)
    stage_at: Mapped[datetime] = mapped_column(UtcDateTime)


class ForecastRow(Base):
    """See ``harness_api.forecasts.ForecastRecord``. The database refuses UPDATE and DELETE here,
    and a row whose target session has closed.

    ``payload`` is text, not JSONB, because ``hash`` covers its exact bytes. The probability is in
    it, because a column would round it.
    """

    __tablename__ = "forecasts"
    __table_args__ = (
        Index("ix_forecasts_instrument_made", "instrument_id", "made_at"),
        Index("ix_forecasts_model_day", "model_version", "base_day"),
    )

    seq: Mapped[int] = mapped_column(Sequence64, primary_key=True, autoincrement=False)
    id: Mapped[str] = mapped_column(String(64), unique=True)
    instrument_id: Mapped[str] = mapped_column(String(40))
    model_version: Mapped[str] = mapped_column(String(64))
    decision: Mapped[str] = mapped_column(String(16))
    made_at: Mapped[datetime] = mapped_column(UtcDateTime)
    recorded_at: Mapped[datetime] = mapped_column(UtcDateTime)
    base_day: Mapped[date] = mapped_column(Date)
    target_day: Mapped[date] = mapped_column(Date, index=True)
    late: Mapped[bool]
    is_sample: Mapped[bool]
    horizon: Mapped[int | None]
    input_hash: Mapped[str | None] = mapped_column(String(64))
    stage: Mapped[str | None] = mapped_column(String(16))  # what the model was used for then
    reason: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[str] = mapped_column(Text)
    previous_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))


class LeadDayRow(Base):
    """See ``harness_api.leads.LeadStore``. The database refuses UPDATE and DELETE here."""

    __tablename__ = "lead_days"
    __table_args__ = (UniqueConstraint("is_sample", "day", name="uq_lead_days_sample_day"),)

    seq: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    day: Mapped[date] = mapped_column(Date)
    is_sample: Mapped[bool]
    recorded_at: Mapped[datetime] = mapped_column(UtcDateTime)
    payload: Mapped[str] = mapped_column(Text)  # text, not JSONB: the hash covers its exact bytes
    previous_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))


class IdeaBriefRow(Tenant, Base):
    """The ranked brief of one session. See ``harness_api.ideas``. Rows are only added."""

    __tablename__ = "idea_briefs"

    organisation_id: Mapped[str] = _organisation_key()
    is_sample: Mapped[bool] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    made_at: Mapped[datetime] = mapped_column(UtcDateTime)
    payload: Mapped[str] = mapped_column(Text)


class LeadMessageChoiceRow(Tenant, Base):
    """Whether a person gets the evening's leads by e-mail. See ``harness_api.lead_messages``."""

    __tablename__ = "lead_message_choices"

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    enabled: Mapped[bool]
    when_empty: Mapped[bool]  # a message also on a day without a lead
    last_day: Mapped[date | None] = mapped_column(Date)  # marked before that list was sent
    last_sent: Mapped[bool] = mapped_column(server_default=false())  # the mail server took it


class BarRow(Base):
    """Price bars, see ``harness.domain.Bar``. PostgreSQL keeps one partition per UTC month.

    Before the first bar of a month, run ``SELECT add_bars_month(day)``, or the insert is refused.
    """

    __tablename__ = "bars"
    __table_args__ = ({"postgresql_partition_by": "RANGE (start)"},)

    instrument_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    interval: Mapped[str] = mapped_column(String(8), primary_key=True)
    provider: Mapped[str] = mapped_column(String(40), primary_key=True)
    start: Mapped[datetime] = mapped_column(UtcDateTime, primary_key=True)
    open: Mapped[Decimal] = mapped_column(Amount)
    high: Mapped[Decimal] = mapped_column(Amount)
    low: Mapped[Decimal] = mapped_column(Amount)
    close: Mapped[Decimal] = mapped_column(Amount)
    volume: Mapped[int] = mapped_column(BigInteger)


def in_the_models(name: str | None, kind: str, _: Any = None) -> bool:
    """For Alembic's comparison: what only PostgreSQL has is made by hand in the migrations.

    That is each month of ``bars``, and the keys that hold a row to its own organisation.
    """
    given = name or ""
    if kind == "table":
        return not given.startswith("bars_")
    return not given.startswith(("uq_organisation_", "fk_organisation_"))


def is_database_down(error: BaseException) -> bool:
    """True when the database can't be reached, as opposed to a mistake in a query."""
    if isinstance(error, DBAPIError) and error.connection_invalidated:
        return True
    return isinstance(error, OperationalError | InterfaceError | PoolTimeout)


def _dumps(value: Any) -> str:
    return orjson.dumps(value).decode()


def _use_wal(cursor: Any) -> None:
    """WAL lets readers carry on while one writer commits.

    SQLite doesn't wait for a lock here, so two processes that open a new file at once need a retry.
    """
    for attempts_left in reversed(range(50)):
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            return
        except sqlite3.OperationalError:
            if not attempts_left:
                raise
            time.sleep(0.02)


def create_engine(url: str, pool_size: int = 10) -> AsyncEngine:
    parsed = make_url(url)
    if parsed.get_backend_name() != "sqlite":
        engine = create_async_engine(
            url,
            hide_parameters=True,  # an error in the log must not show what a query held
            pool_size=pool_size,
            max_overflow=pool_size,
            pool_pre_ping=True,
            pool_recycle=1800,
            pool_timeout=10,
            json_serializer=_dumps,
            json_deserializer=orjson.loads,
            connect_args={"timeout": 5, "server_settings": {"statement_timeout": "15000"}},
        )

        @event.listens_for(engine.sync_engine, "do_connect")
        def _connect(dialect: Any, _: Any, args: Any, options: Any) -> Any:
            # The driver raises its own errors here. Give them the one shape the app checks for.
            try:
                return dialect.connect(*args, **options)
            except (OSError, asyncpg.PostgresError, asyncpg.InterfaceError) as error:
                raise OperationalError("connect", None, error) from error

        return engine
    if parsed.database and parsed.database != ":memory:":
        Path(parsed.database).parent.mkdir(parents=True, exist_ok=True)
    engine = create_async_engine(
        url, hide_parameters=True, json_serializer=_dumps, json_deserializer=orjson.loads
    )

    @event.listens_for(engine.sync_engine, "connect")
    def _tune(connection: Any, _: Any) -> None:
        cursor = connection.cursor()
        _use_wal(cursor)
        for pragma in (
            "synchronous=NORMAL",
            "foreign_keys=ON",
            f"busy_timeout={_BUSY_MS}",
        ):
            cursor.execute(f"PRAGMA {pragma}")
        cursor.close()

    return engine


def create_sessions(engine: AsyncEngine) -> Sessions:
    """Its sessions only find the rows of the caller's organisation, see ``tenancy``."""
    return async_sessionmaker(engine, expire_on_commit=False, sync_session_class=TenantSession)


def alembic_config(connection: Connection | None = None) -> Config:
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
    if connection is not None:
        config.attributes["connection"] = connection
    return config


@asynccontextmanager
async def listening(
    engine: AsyncEngine | None, channel: str, heard: Callable[[], None]
) -> AsyncIterator[None]:
    """Call ``heard`` on each message of a PostgreSQL channel. Without PostgreSQL there is none.

    It has a connection of its own and doesn't say when that breaks, so look now and then too.
    """
    if engine is None or engine.dialect.name != "postgresql":
        yield
        return

    def called(*_: Any) -> None:
        heard()

    async with engine.connect() as connection:
        driver: Any = (await connection.get_raw_connection()).driver_connection
        await driver.add_listener(channel, called)
        try:
            yield
        finally:
            if not driver.is_closed():
                await driver.remove_listener(channel, called)


async def is_up(engine: AsyncEngine) -> bool:
    """Whether the database answers within two seconds."""
    try:
        async with asyncio.timeout(2), engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except (SQLAlchemyError, OSError, TimeoutError):
        return False
    return True


async def migrate(engine: AsyncEngine, revision: str = "head") -> None:
    await _run(engine, lambda config: command.upgrade(config, revision))


async def downgrade(engine: AsyncEngine, revision: str = "base") -> None:
    await _run(engine, lambda config: command.downgrade(config, revision))


async def _run(engine: AsyncEngine, action: Callable[[Config], None]) -> None:
    async with engine.begin() as connection:
        if connection.dialect.name == "postgresql":
            # Several workers start at once; the first one migrates and the rest wait for it.
            await connection.execute(text("SET LOCAL statement_timeout = 0"))
            await connection.execute(
                text("SELECT pg_advisory_xact_lock(:key)"), {"key": _MIGRATION_LOCK}
            )
        else:
            # SQLite's driver opens no transaction for CREATE TABLE. Without one, a migration that
            # stops half way leaves tables behind and can't run again. It also puts others in line.
            await connection.execute(text("PRAGMA busy_timeout=60000"))
            await connection.execute(text("BEGIN IMMEDIATE"))
            await connection.execute(text(f"PRAGMA busy_timeout={_BUSY_MS}"))
        await connection.run_sync(lambda sync: action(alembic_config(sync)))
