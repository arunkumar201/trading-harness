"""E-mail addresses on accounts, and signing in with a company's own provider (OpenID Connect).

A session now says how it was opened. One that a company's provider opened counts as a recent
sign-in only from the moment that the provider says the person proved who they are (``proved_at``).

``company_login`` holds each organisation's provider, ``company_identities`` who is who there, and
``company_login_steps`` the sign-ins that are on their way: only a hash of the browser's ticket.

Revision ID: 0050
Revises: 0062
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from harness_api.migrations.isolation import any_organisation, isolate, same_organisation

revision = "0050"
down_revision = "0062"
branch_labels = None
depends_on = None

_MOMENT = sa.DateTime(timezone=True)
_NEW = ("company_login", "company_identities", "company_login_steps")


def _organisation(*, primary_key: bool = False) -> sa.Column[str]:
    return sa.Column(
        "organisation_id",
        sa.String(32),
        nullable=False,
        server_default="default",
        primary_key=primary_key,
    )


def upgrade() -> None:
    op.add_column("users", sa.Column("email", sa.String(254), nullable=True))
    op.create_index(
        "uq_users_organisation_email", "users", ["organisation_id", "email"], unique=True
    )
    op.add_column("invitations", sa.Column("email", sa.String(254), nullable=True))
    for table in ("login_sessions", "login_steps"):
        op.add_column(
            table, sa.Column("company", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        op.add_column(table, sa.Column("proved_at", _MOMENT, nullable=True))
    op.create_table(
        "company_login",
        _organisation(primary_key=True),
        sa.Column("issuer", sa.String(255), nullable=False),
        sa.Column("client_id", sa.String(255), nullable=False),
        sa.Column("sealed_secret", sa.Text(), nullable=True),
        sa.Column("label", sa.String(40), nullable=False),
        sa.Column("domains", sa.JSON(), nullable=False),
        sa.Column("new_role", sa.String(16), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("changed_at", _MOMENT, nullable=False),
        # Never an admin, whatever the app says.
        sa.CheckConstraint("new_role IN ('viewer', 'trader')", name="ck_company_login_new_role"),
    )
    op.create_table(
        "company_identities",
        _organisation(primary_key=True),
        sa.Column("issuer", sa.String(255), primary_key=True),
        sa.Column("subject", sa.String(255), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(32),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("created_at", _MOMENT, nullable=False),
    )
    op.create_table(
        "company_login_steps",
        sa.Column("id_hash", sa.String(64), primary_key=True),
        _organisation(),
        sa.Column("issuer", sa.String(255), nullable=False),
        sa.Column("client_id", sa.String(255), nullable=False),
        sa.Column("again", sa.Boolean(), nullable=False),
        sa.Column("created_at", _MOMENT, nullable=False),
        sa.Column("expires_at", _MOMENT, nullable=False),
    )
    if op.get_bind().dialect.name == "postgresql":
        for table in _NEW:
            op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO harness_api")
        same_organisation("company_identities", "user_id", "users", cascade=True)
        isolate("company_login")
        isolate("company_identities")
        # Whose sign-in it is shows only once it was found by the ticket.
        isolate("company_login_steps", purpose="sign_in")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        any_organisation("company_identities", "user_id", "users")
    for table in reversed(_NEW):
        op.drop_table(table)
    for table in ("login_steps", "login_sessions"):
        op.drop_column(table, "proved_at")
        op.drop_column(table, "company")
    op.drop_column("invitations", "email")
    op.drop_index("uq_users_organisation_email", "users")
    op.drop_column("users", "email")
