"""Organisations: whose user and whose session it is.

Everything from before belongs to the first organisation, and an installation that never makes
another one works as before. So does the version before this one next to it: the columns' defaults
fill in the first organisation. A user's name is now only taken within an organisation.

A downgrade refuses while there is a second organisation, because the older version would put its
people in with the others.

Revision ID: 0020
Revises: 0018
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0018"
branch_labels = None
depends_on = None

FIRST = "default"
_NAMES = {"uq": "uq_%(table_name)s_%(column_0_name)s"}
_ROLE = sa.CheckConstraint("role IN ('viewer', 'trader', 'admin')", name="ck_users_role")


def _organisation() -> sa.Column[str]:
    return sa.Column("organisation_id", sa.String(32), nullable=False, server_default=FIRST)


def upgrade() -> None:
    table = op.create_table(
        "organisations",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("slug", sa.String(32), nullable=False, unique=True),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("suspended_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute(
        table.insert().values(
            id=FIRST, slug=FIRST, name="My organisation", created_at=sa.func.current_timestamp()
        )
    )
    for name in ("users", "login_sessions", "login_attempts"):
        op.add_column(name, _organisation())
    op.add_column(
        "users", sa.Column("operator", sa.Boolean(), nullable=False, server_default=sa.false())
    )
    if op.get_bind().dialect.name == "postgresql":
        op.drop_constraint("users_name_key", "users", type_="unique")
        op.create_unique_constraint(
            "uq_users_organisation_name", "users", ["organisation_id", "name"]
        )
        # Every process logs and checks by organisation. Only the API makes and changes them.
        op.execute("GRANT SELECT ON organisations TO harness_core, harness_api, harness_worker")
        op.execute("GRANT INSERT, UPDATE ON organisations TO harness_api")
        return
    with op.batch_alter_table("users", naming_convention=_NAMES, table_args=(_ROLE,)) as users:
        users.drop_constraint("uq_users_name", type_="unique")
        users.create_unique_constraint("uq_users_organisation_name", ["organisation_id", "name"])


def downgrade() -> None:
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM organisations")) != 1:
        raise RuntimeError("There is more than one organisation, so this can't be undone.")
    if op.get_bind().dialect.name == "postgresql":
        op.drop_constraint("uq_users_organisation_name", "users", type_="unique")
        op.create_unique_constraint("users_name_key", "users", ["name"])
    else:
        with op.batch_alter_table("users", table_args=(_ROLE,)) as users:
            users.drop_constraint("uq_users_organisation_name", type_="unique")
            users.create_unique_constraint("uq_users_name", ["name"])
    op.drop_column("users", "operator")
    for name in ("login_attempts", "login_sessions", "users"):
        op.drop_column(name, "organisation_id")
    op.drop_table("organisations")
