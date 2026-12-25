"""How deep a research run goes, its timeline, and what each AI model call cost.

The last two hold customers' rows, so each has its organisation and row security.

Revision ID: 0082
Revises: 0081
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from harness_api.migrations.isolation import any_organisation, isolate, same_organisation

revision = "0082"
down_revision = "0081"
branch_labels = None
depends_on = None

_MOMENT = sa.DateTime(timezone=True)
_LONG = sa.BigInteger()
_EVERYONE = "harness_core, harness_api, harness_worker"
_WRITERS = "harness_api, harness_worker"
_ACTIVE = "status IN ('queued', 'running')"
_ONE_ACTIVE = "uq_research_runs_active_request"


def upgrade() -> None:
    op.add_column(
        "research_runs",
        sa.Column("depth", sa.String(16), nullable=False, server_default="standard"),
    )
    _one_active_run_per("requested_by", "symbol", "question", "depth")
    op.create_table(
        "research_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        _organisation(),
        sa.Column(
            "run_id",
            sa.String(32),
            sa.ForeignKey("research_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("step", sa.String(32), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("detail", sa.String(300), nullable=False),
        sa.Column("at", _MOMENT, nullable=False),
    )
    op.create_index("ix_research_events_run", "research_events", ["run_id", "id"])
    op.create_table(
        "ai_usage",
        sa.Column("id", sa.String(32), primary_key=True),
        _organisation(),
        sa.Column("owner_id", sa.String(32), nullable=False, server_default="owner"),
        sa.Column("feature", sa.String(16), nullable=False),
        sa.Column("model", sa.String(80), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("input_tokens", _LONG, nullable=False),
        sa.Column("output_tokens", _LONG, nullable=False),
        sa.Column("cost_micros", _LONG, nullable=False),
        sa.Column("trace_id", sa.String(64), nullable=False),
        sa.Column("created_at", _MOMENT, nullable=False),
    )
    op.create_index(
        "ix_ai_usage_feature_created", "ai_usage", ["organisation_id", "feature", "created_at"]
    )
    op.create_index("ix_ai_usage_created", "ai_usage", ["organisation_id", "created_at"])
    if op.get_bind().dialect.name == "postgresql":
        op.execute(f"GRANT SELECT ON research_events, ai_usage TO {_EVERYONE}")
        op.execute(f"GRANT INSERT ON research_events TO {_WRITERS}")
        op.execute(f"GRANT USAGE ON SEQUENCE research_events_id_seq TO {_WRITERS}")
        op.execute(f"GRANT INSERT, UPDATE ON ai_usage TO {_WRITERS}")
        same_organisation("research_events", "run_id", "research_runs", cascade=True)
        isolate("research_events")
        isolate("ai_usage")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        any_organisation("research_events", "run_id", "research_runs")
    op.drop_table("ai_usage")
    op.drop_table("research_events")
    # The older version allows one active run of a question, so the dearer one is stopped.
    op.execute(
        "UPDATE research_runs SET status = 'cancelled', lease_until = NULL "
        "WHERE status IN ('queued', 'running') AND depth <> 'standard'"
    )
    _one_active_run_per("requested_by", "symbol", "question")
    op.drop_column("research_runs", "depth")


def _organisation() -> sa.Column[str]:
    return sa.Column("organisation_id", sa.String(32), nullable=False, server_default="default")


def _one_active_run_per(*columns: str) -> None:
    op.drop_index(_ONE_ACTIVE, "research_runs")
    op.create_index(
        _ONE_ACTIVE,
        "research_runs",
        list(columns),
        unique=True,
        sqlite_where=sa.text(_ACTIVE),
        postgresql_where=sa.text(_ACTIVE),
    )
