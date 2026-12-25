"""The real list of NSE and BSE shares, and each time it was taken in.

Only adds, so the version before this one keeps working next to it.

Revision ID: 0115
Revises: 0114
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0115"
down_revision = "0114"
branch_labels = None
depends_on = None

_JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "listings",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("exchange", sa.String(3), nullable=False),
        sa.Column("symbol", sa.String(40), nullable=False),
        sa.Column("ticker", sa.String(32), nullable=False),
        sa.Column("scrip_code", sa.String(16), nullable=True),
        sa.Column("isin", sa.String(12), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("series", sa.String(8), nullable=False),
        sa.Column("board", sa.String(4), nullable=False),
        sa.Column("status", sa.String(8), nullable=False),
        sa.Column("first_seen", sa.Date(), nullable=False),
        sa.Column("last_seen", sa.Date(), nullable=False),
        sa.Column("missed_syncs", sa.Integer(), nullable=False),
        sa.Column("old_tickers", _JSON, nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.UniqueConstraint("exchange", "isin", name="uq_listings_isin"),
    )
    op.create_index("ix_listings_symbol", "listings", ["symbol"])
    op.create_table(
        "listing_syncs",
        sa.Column(
            "id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            primary_key=True,
            autoincrement=True,
        ),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("exchange", sa.String(3), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("file_date", sa.Date(), nullable=False),
        sa.Column("counts", _JSON, nullable=False),
        sa.Column("result", sa.String(8), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
    )
    if op.get_bind().dialect.name == "postgresql":
        # The daily job, and the command that an operator runs in the worker, write. Nothing is
        # ever deleted.
        for table in ("listings", "listing_syncs"):
            op.execute(f"GRANT SELECT ON {table} TO harness_core, harness_api, harness_worker")
            op.execute(f"GRANT INSERT ON {table} TO harness_worker")
        op.execute("GRANT UPDATE ON listings TO harness_worker")
        op.execute("GRANT USAGE ON SEQUENCE listing_syncs_id_seq TO harness_worker")


def downgrade() -> None:
    op.drop_table("listing_syncs")
    op.drop_index("ix_listings_symbol", "listings")
    op.drop_table("listings")
