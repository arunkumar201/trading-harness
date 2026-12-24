"""The card of each model, with its test report, so that the API can show it without the files.

Only adds, so the version before this one keeps working next to it.

Revision ID: 0020
Revises: 0017
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0020"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The grants of 0010 are on the whole table: everyone reads it and the worker adds rows. It may
    # still change only the stage, so a report stays as it was written.
    op.add_column(
        "models", sa.Column("card", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("models", "card")
